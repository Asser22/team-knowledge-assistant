"""Unit tests for chunking, Appendix F.2."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from src.ingest import pipeline, split
from tests.conftest import make_messages


def test_short_task_produces_exactly_one_piece(sample_task):
    drafts = split.split_task(sample_task, max_tokens=600)
    assert len(drafts) == 1


def test_very_long_task_produces_several_pieces_each_carrying_the_title(sample_task):
    long_task = sample_task.model_copy(
        update={"description": "\n\n".join(f"Paragraph {i} " + "word " * 120 for i in range(12))}
    )
    drafts = split.split_task(long_task, max_tokens=400)

    assert len(drafts) > 1
    for draft in drafts:
        assert long_task.title in draft.text


def test_thread_of_thirty_messages_produces_expected_number_of_pieces():
    messages = make_messages("T-X", 30, gap_minutes=10)

    drafts = split.split_chat(
        messages,
        messages_per_piece=8,
        max_tokens=10_000,
        overlap_pct=0,
        time_gap_break_hours=6,
    )

    assert len(drafts) == 4  # 30 messages / 8 per piece, rounded up
    assert sum(len(d.messages) for d in drafts) == 30


def test_a_message_is_never_split_across_two_pieces():
    messages = make_messages("T-X", 20, gap_minutes=5)

    drafts = split.split_chat(
        messages,
        messages_per_piece=5,
        max_tokens=10_000,
        overlap_pct=0,
        time_gap_break_hours=6,
    )

    seen_ids = [m.message_id for d in drafts for m in d.messages]
    # Every message appears whole; with no overlap it appears exactly once.
    assert sorted(seen_ids) == sorted(m.message_id for m in messages)


def test_gap_of_more_than_configured_hours_starts_a_new_piece():
    start = datetime(2026, 3, 2, 9, 0)
    early = make_messages("T-X", 3, start=start, gap_minutes=10)
    late = make_messages("T-X", 3, start=start + timedelta(hours=48), gap_minutes=10)
    for index, message in enumerate(late):
        late[index] = message.model_copy(update={"message_id": f"late-{index}"})

    drafts = split.split_chat(
        early + late,
        messages_per_piece=20,  # high enough that only the gap can cause a break
        max_tokens=10_000,
        overlap_pct=0,
        time_gap_break_hours=6,
    )

    assert len(drafts) == 2
    assert len(drafts[0].messages) == 3
    assert len(drafts[1].messages) == 3


def test_overlap_between_consecutive_pieces_matches_configured_percentage():
    messages = make_messages("T-X", 20, gap_minutes=5)

    drafts = split.split_chat(
        messages,
        messages_per_piece=10,
        max_tokens=10_000,
        overlap_pct=20,  # 20 percent of 10 messages = 2 messages carried over
        time_gap_break_hours=6,
    )

    assert len(drafts) >= 2
    first_ids = [m.message_id for m in drafts[0].messages]
    second_ids = [m.message_id for m in drafts[1].messages]
    shared = [mid for mid in second_ids if mid in first_ids]
    assert len(shared) == 2


def test_overlap_is_not_carried_across_a_time_gap():
    start = datetime(2026, 3, 2, 9, 0)
    early = make_messages("T-X", 4, start=start, gap_minutes=5)
    late = make_messages("T-X", 4, start=start + timedelta(hours=48), gap_minutes=5)
    for index, message in enumerate(late):
        late[index] = message.model_copy(update={"message_id": f"late-{index}"})

    drafts = split.split_chat(
        early + late,
        messages_per_piece=10,
        max_tokens=10_000,
        overlap_pct=20,
        time_gap_break_hours=6,
    )

    first_ids = {m.message_id for m in drafts[0].messages}
    second_ids = {m.message_id for m in drafts[1].messages}
    assert not (first_ids & second_ids)


def test_chat_pieces_keep_the_author_label_with_each_message():
    messages = make_messages("T-X", 3, gap_minutes=5)
    rendered = split.render_chat_text(messages)

    for message in messages:
        assert message.author_id in rendered
        assert message.text in rendered


def test_pieces_are_neither_one_word_nor_enormous(fixture_tasks, fixture_chat):
    pieces = []
    for task in fixture_tasks:
        pieces.extend(pipeline.build_pieces_for_task(task, fixture_chat.get(task.task_id, [])))

    assert pieces
    for piece in pieces:
        words = len(piece.text_for_display.split())
        assert words > 1, f"piece {piece.piece_id} is a single word"
        assert split.estimate_tokens(piece.text_for_search) < 2000


@pytest.mark.parametrize("token_budget", [200, 400, 800])
def test_chat_pieces_respect_the_token_budget(token_budget):
    messages = make_messages("T-X", 40, gap_minutes=5)

    drafts = split.split_chat(
        messages,
        messages_per_piece=50,  # only the token budget can cause a break here
        max_tokens=token_budget,
        overlap_pct=0,
        time_gap_break_hours=6,
    )

    for draft in drafts:
        rendered = split.render_chat_text(draft.messages)
        # A single message longer than the budget cannot be split, so allow that case.
        if len(draft.messages) > 1:
            assert split.estimate_tokens(rendered) <= token_budget * 1.5
