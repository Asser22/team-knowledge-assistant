"""Conversation history for multi turn questions.

Question rewriting resolves references such as "the other one" using the
conversation so far (design doc 9.6 step 1), so the previous turns have to be
kept somewhere.

History is stored per conversation and per user. The user is part of the key
deliberately: a conversation id is supplied by the client, and without the user
in the key one person could pass another person's conversation id and read their
questions back. The privacy filter still runs on every turn regardless, so this
protects the question text rather than the retrieved content.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field

MAX_CONVERSATIONS = 500
MAX_TURNS_KEPT = 6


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

    In memory is sufficient for the proof of concept, where the goal is proving
    the answers are correct rather than surviving a restart.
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


store = ConversationStore()
