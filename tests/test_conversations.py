"""Tests for the conversation store."""

from __future__ import annotations

from src.api.conversations import MAX_TURNS_KEPT, ConversationStore


def test_history_is_empty_for_a_new_conversation():
    store = ConversationStore()
    assert store.history("user_alice", "c1") == ""
    assert store.history("user_alice", None) == ""


def test_turns_are_returned_in_order():
    store = ConversationStore()
    store.record("user_alice", "c1", "first question", "first answer")
    store.record("user_alice", "c1", "second question", "second answer")

    history = store.history("user_alice", "c1")
    assert history.index("first question") < history.index("second question")


def test_one_users_conversation_is_not_visible_to_another():
    """A conversation id comes from the client, so it alone must not grant access."""
    store = ConversationStore()
    store.record("user_alice", "shared-id", "what did we agree?", "we agreed on 25 March")

    assert store.history("user_bassem", "shared-id") == ""


def test_only_the_most_recent_turns_are_kept():
    store = ConversationStore()
    for index in range(MAX_TURNS_KEPT + 4):
        store.record("user_alice", "c1", f"question {index}", f"answer {index}")

    history = store.history("user_alice", "c1")
    assert "question 0" not in history
    assert f"question {MAX_TURNS_KEPT + 3}" in history


def test_the_store_is_bounded():
    store = ConversationStore(max_conversations=3)
    for index in range(10):
        store.record("user_alice", f"c{index}", "q", "a")

    assert len(store._conversations) == 3
    # The oldest conversations were evicted, the newest survive.
    assert store.history("user_alice", "c0") == ""
    assert store.history("user_alice", "c9") != ""


def test_long_answers_are_truncated_in_history():
    store = ConversationStore()
    store.record("user_alice", "c1", "q", "x" * 5000)

    history = store.history("user_alice", "c1")
    assert len(history) < 1000
