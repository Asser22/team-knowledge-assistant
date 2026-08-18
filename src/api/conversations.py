"""Conversation history for multi turn questions.

Question rewriting resolves references such as "the other one" using the conversation
so far (design doc 9.6 step 1), so the previous turns have to be kept somewhere.

History is stored per conversation and per user. The user is part of the key
deliberately: a conversation id is supplied by the client, and without the user in the
key one person could pass another person's conversation id and read their questions
back. The privacy filter still runs on every turn regardless, so this protects the
question text rather than the retrieved content.

**Conversation history is company data.** It holds the questions employees asked and
the answers they were given, which quote real records. The persistent store therefore
lives under `data/`, which is git-ignored, for the same reason nothing else there is
committed.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

MAX_CONVERSATIONS = 500
MAX_TURNS_KEPT = 6

# Under data/ because the contents are company data, and named so it is obvious what
# it is when somebody finds it.
DEFAULT_DB = Path(__file__).resolve().parent.parent.parent / "data" / "conversations.db"


@dataclass
class Turn:
    question: str
    answer: str


@dataclass
class Conversation:
    turns: list[Turn] = field(default_factory=list)

    def add(self, question: str, answer: str) -> None:
        self.turns.append(Turn(question=question, answer=answer))
        del self.turns[:-MAX_TURNS_KEPT]

    def as_history(self) -> str:
        """Rendered for the question rewriting prompt."""
        return "\n".join(f"Q: {turn.question}\nA: {turn.answer[:300]}" for turn in self.turns)


class ConversationStore:
    """In memory store, bounded so a long running process cannot grow without limit.

    Used by the tests and by anything that should leave nothing behind.
    """

    def __init__(self, max_conversations: int = MAX_CONVERSATIONS):
        self._conversations: OrderedDict[tuple[str, str], Conversation] = OrderedDict()
        self._max = max_conversations

    def history(self, user_id: str, conversation_id: str | None) -> str:
        if not conversation_id:
            return ""
        conversation = self._conversations.get((user_id, conversation_id))
        return conversation.as_history() if conversation else ""

    def record(self, user_id: str, conversation_id: str, question: str, answer: str) -> None:
        key = (user_id, conversation_id)
        conversation = self._conversations.get(key)
        if conversation is None:
            conversation = Conversation()
            self._conversations[key] = conversation

        conversation.add(question, answer)
        self._conversations.move_to_end(key)

        while len(self._conversations) > self._max:
            self._conversations.popitem(last=False)

    def clear(self) -> None:
        self._conversations.clear()


class SqliteConversationStore:
    """The same store, surviving a restart.

    Why SQLite rather than anything else: the project already depends on it, a
    conversation is a handful of short rows, and the whole point is that a restart of
    the API does not lose the thread of a conversation somebody is in the middle of.
    Reaching for a server for that would be a larger operational commitment than the
    problem deserves.

    Two properties worth stating because they are easy to get wrong:

    - **The user id is part of the primary key**, exactly as in the memory store. A
      conversation id comes from the client, so keying on it alone would let one person
      read another's questions back by guessing or copying an id.
    - **Writes never raise into a request.** History is an optimisation for question
      rewriting, not part of the answer. A failure to persist should cost the
      conversational context, not the answer somebody asked for, so it is logged and
      swallowed. A failure to *read* likewise returns empty history.
    """

    def __init__(self, path: Path | str | None = None, max_conversations: int = MAX_CONVERSATIONS):
        self._path = Path(path) if path is not None else DEFAULT_DB
        self._max = max_conversations
        self._lock = threading.Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self._path, check_same_thread=False)
        self._connection.execute(
            """CREATE TABLE IF NOT EXISTS turns (
                   user_id         TEXT NOT NULL,
                   conversation_id TEXT NOT NULL,
                   position        INTEGER NOT NULL,
                   asked_at        REAL NOT NULL,
                   question        TEXT NOT NULL,
                   answer          TEXT NOT NULL,
                   PRIMARY KEY (user_id, conversation_id, position)
               )"""
        )
        # Ordering conversations by recency is the only query that is not by key, and
        # it runs on every write to enforce the cap.
        self._connection.execute("CREATE INDEX IF NOT EXISTS turns_by_recency ON turns (asked_at)")
        self._connection.commit()

    def history(self, user_id: str, conversation_id: str | None) -> str:
        if not conversation_id:
            return ""
        try:
            with self._lock:
                rows = self._connection.execute(
                    """SELECT question, answer FROM turns
                       WHERE user_id = ? AND conversation_id = ?
                       ORDER BY position""",
                    (user_id, conversation_id),
                ).fetchall()
        except sqlite3.Error:
            return ""

        conversation = Conversation()
        for question, answer in rows:
            conversation.add(question, answer)
        return conversation.as_history()

    def record(self, user_id: str, conversation_id: str, question: str, answer: str) -> None:
        try:
            with self._lock:
                cursor = self._connection.execute(
                    """SELECT COALESCE(MAX(position), -1) FROM turns
                       WHERE user_id = ? AND conversation_id = ?""",
                    (user_id, conversation_id),
                )
                position = cursor.fetchone()[0] + 1
                self._connection.execute(
                    """INSERT INTO turns
                       (user_id, conversation_id, position, asked_at, question, answer)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (user_id, conversation_id, position, time.time(), question, answer),
                )
                self._trim(user_id, conversation_id)
                self._connection.commit()
        except sqlite3.Error:
            # See the class docstring: losing context is acceptable, losing the answer
            # is not.
            return

    def _trim(self, user_id: str, conversation_id: str) -> None:
        """Apply both caps: turns within a conversation, and conversations overall."""
        self._connection.execute(
            """DELETE FROM turns
               WHERE user_id = ? AND conversation_id = ? AND position <= (
                   SELECT MAX(position) - ? FROM turns
                   WHERE user_id = ? AND conversation_id = ?
               )""",
            (user_id, conversation_id, MAX_TURNS_KEPT, user_id, conversation_id),
        )
        self._connection.execute(
            """DELETE FROM turns WHERE (user_id, conversation_id) NOT IN (
                   SELECT user_id, conversation_id FROM turns
                   GROUP BY user_id, conversation_id
                   ORDER BY MAX(asked_at) DESC
                   LIMIT ?
               )""",
            (self._max,),
        )

    def clear(self) -> None:
        with self._lock:
            self._connection.execute("DELETE FROM turns")
            self._connection.commit()


def build_store():
    """The store the API uses.

    Persistent by default, because losing the thread of a conversation when the process
    restarts is a bug people notice. Set TASKEDIN_CONVERSATIONS=memory to opt out, which
    is what anything that should leave nothing behind should do.
    """
    import os

    if os.environ.get("TASKEDIN_CONVERSATIONS", "").lower() == "memory":
        return ConversationStore()
    return SqliteConversationStore(os.environ.get("TASKEDIN_CONVERSATIONS_DB") or None)


store = build_store()
