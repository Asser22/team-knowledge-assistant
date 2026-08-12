"""Tests for the recency preference, Phase 9 Step 3.

Off by default. These prove the lever works and, importantly, that it is a tie
breaker rather than a filter: relevance still dominates, so genuinely relevant old
content is not pushed out by recent noise.
"""

from __future__ import annotations

from datetime import date, datetime

from src.search.retrieve import RetrievedPiece, _prefer_recent

TODAY = date(2026, 8, 12)


def piece(task_id: str, score: float, when: datetime | None) -> RetrievedPiece:
    return RetrievedPiece(
        piece_id=f"p-{task_id}",
        text_for_search="",
        text_for_display="",
        task_id=task_id,
        source_type="chat",
        timestamp=when,
        author_id=None,
        task_status="open",
        parent_ref="",
        original_ref="",
        score=score,
        rerank_score=score,
    )


def test_with_equal_relevance_the_more_recent_piece_wins():
    old = piece("old", 0.80, datetime(2020, 1, 1))
    recent = piece("recent", 0.80, datetime(2026, 8, 1))

    ordered = _prefer_recent([old, recent], weight=0.1, today=TODAY)

    assert [p.task_id for p in ordered] == ["recent", "old"]


def test_a_clearly_more_relevant_old_piece_still_wins():
    """The whole point of a small weight: relevance dominates. A question about what
    was agreed three years ago must still find the record from three years ago."""
    old_but_relevant = piece("old", 0.90, datetime(2020, 1, 1))
    recent_but_weak = piece("recent", 0.40, datetime(2026, 8, 1))

    ordered = _prefer_recent([old_but_relevant, recent_but_weak], weight=0.1, today=TODAY)

    assert [p.task_id for p in ordered] == ["old", "recent"]


def test_a_large_weight_can_override_relevance_which_is_why_it_stays_small():
    old_but_relevant = piece("old", 0.90, datetime(2020, 1, 1))
    recent_but_weak = piece("recent", 0.40, datetime(2026, 8, 1))

    ordered = _prefer_recent([old_but_relevant, recent_but_weak], weight=5.0, today=TODAY)

    assert [p.task_id for p in ordered] == ["recent", "old"]


def test_a_piece_with_no_timestamp_keeps_its_relevance_score():
    dated = piece("dated", 0.50, datetime(2026, 8, 1))
    undated = piece("undated", 0.60, None)

    ordered = _prefer_recent([dated, undated], weight=0.1, today=TODAY)

    # The undated piece is not penalised into oblivion; it keeps its own score.
    assert [p.task_id for p in ordered] == ["undated", "dated"]


def test_an_empty_list_is_returned_unchanged():
    assert _prefer_recent([], weight=0.1, today=TODAY) == []


def test_ordering_falls_back_to_the_search_score_when_there_is_no_rerank_score():
    first = piece("first", 0.90, datetime(2026, 8, 1))
    second = piece("second", 0.50, datetime(2026, 8, 1))
    first.rerank_score = None
    second.rerank_score = None

    ordered = _prefer_recent([second, first], weight=0.1, today=TODAY)

    assert [p.task_id for p in ordered] == ["first", "second"]


def test_recency_decays_smoothly_rather_than_cutting_off():
    """Two pieces a year apart should differ, but not enormously, so the preference
    behaves as a gradient rather than a cliff."""
    one_year = piece("one_year", 0.80, datetime(2025, 8, 12))
    two_years = piece("two_years", 0.80, datetime(2024, 8, 12))
    six_years = piece("six_years", 0.80, datetime(2020, 8, 12))

    ordered = _prefer_recent([six_years, two_years, one_year], weight=0.1, today=TODAY)

    assert [p.task_id for p in ordered] == ["one_year", "two_years", "six_years"]


def test_the_default_configuration_leaves_the_ranking_untouched():
    """The lever is off by default, so search behaviour does not change until someone
    deliberately turns it on in Phase 9."""
    from src import config

    assert config.get("retrieval", "recency_weight", default=0.0) == 0.0
