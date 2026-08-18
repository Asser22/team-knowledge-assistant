"""Conversation history surviving a restart.

The memory store was adequate while the goal was proving answers correct. It stops
being adequate the moment somebody is mid-conversation when the process restarts,
because the next question resolves "the other one" against nothing.

These tests are about the two things that are easy to get wrong when adding
persistence: the user id staying part of the key, and a storage failure not taking the
answer down with it.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.api.conversations import MAX_TURNS_KEPT, ConversationStore, SqliteConversationStore


@pytest.fixture
def db(tmp_path):
    return tmp_path / "conversations.db"


def test_history_survives_a_restart(db):
    store = SqliteConversationStore(db)
    store.record("u1", "c1", "ايه موضوع التأمين؟", "التأمين مكتمل.")

    # A new store on the same file is what a restarted process gets.
    restarted = SqliteConversationStore(db)
    history = restarted.history("u1", "c1")
    assert "ايه موضوع التأمين؟" in history
    assert "التأمين مكتمل" in history


def test_another_user_cannot_read_a_conversation_by_its_id(db):
    """The conversation id comes from the client, so the user must be part of the key.

    Without this, passing somebody else's conversation id reads their questions back.
    The privacy filter still protects retrieved content on every turn; this protects
    the question text, which the filter never sees.
    """
    store = SqliteConversationStore(db)
    store.record("u1", "shared-id", "what did we agree with the client?", "…")

    assert store.history("u2", "shared-id") == ""
    assert store.history("u1", "shared-id") != ""


def test_only_the_last_turns_are_kept(db):
    store = SqliteConversationStore(db)
    for i in range(MAX_TURNS_KEPT + 4):
        store.record("u1", "c1", f"question {i}", f"answer {i}")

    history = SqliteConversationStore(db).history("u1", "c1")
    assert "question 0" not in history
    assert f"question {MAX_TURNS_KEPT + 3}" in history
    assert history.count("Q: ") == MAX_TURNS_KEPT


def test_the_number_of_conversations_is_capped(db):
    store = SqliteConversationStore(db, max_conversations=3)
    for i in range(6):
        store.record("u1", f"c{i}", "q", "a")

    reopened = SqliteConversationStore(db, max_conversations=3)
    kept = [i for i in range(6) if reopened.history("u1", f"c{i}")]
    assert len(kept) == 3, "a long running process must not grow without limit"
    assert kept == [3, 4, 5], "the most recent conversations are the ones kept"


def test_no_history_without_a_conversation_id(db):
    assert SqliteConversationStore(db).history("u1", None) == ""


def test_a_storage_failure_does_not_reach_the_caller(db):
    """History is an optimisation for question rewriting, not part of the answer.

    Losing the context of a conversation is a degraded experience. Losing the answer
    somebody asked for because the history table would not write is a failure, and the
    two must not be coupled.
    """
    store = SqliteConversationStore(db)
    store._connection.close()

    store.record("u1", "c1", "q", "a")  # must not raise
    assert store.history("u1", "c1") == ""


def test_the_memory_store_still_works_and_leaves_nothing_behind(tmp_path):
    store = ConversationStore()
    store.record("u1", "c1", "q", "a")
    assert "q" in store.history("u1", "c1")
    store.clear()
    assert store.history("u1", "c1") == ""
    assert not list(tmp_path.iterdir()), "the memory store must not write anything"


def test_the_store_is_selectable_by_environment(monkeypatch, db):
    from src.api import conversations

    monkeypatch.setenv("TASKEDIN_CONVERSATIONS", "memory")
    assert isinstance(conversations.build_store(), ConversationStore)

    monkeypatch.setenv("TASKEDIN_CONVERSATIONS", "sqlite")
    monkeypatch.setenv("TASKEDIN_CONVERSATIONS_DB", str(db))
    assert isinstance(conversations.build_store(), SqliteConversationStore)


def test_the_table_is_created_on_a_fresh_path(tmp_path):
    path = tmp_path / "nested" / "conversations.db"
    SqliteConversationStore(path)
    assert path.exists()
    with sqlite3.connect(path) as connection:
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master")}
    assert "turns" in tables
