"""Integration tests, Appendix F.3.

Components working together: ingest then search, re-run ingestion, route then
correct path.
"""

from __future__ import annotations

import pytest

from src.ingest import indexer, pipeline
from src.search import collection, retrieve


@pytest.mark.integration
def test_ingest_a_small_fixture_then_search_for_known_content(
    indexed_collection, qdrant_client, user_a
):
    outcome = retrieve.search(
        qdrant_client,
        "what date did we agree with the client for final delivery?",
        user_a,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )

    assert outcome.pieces
    # The agreed date lives in the T-1001 chat thread.
    text = " ".join(p.text_for_display for p in outcome.pieces)
    assert "T-1001" in {p.task_id for p in outcome.pieces} or "25 مارس" in text


@pytest.mark.integration
def test_arabic_dialect_question_finds_arabic_content(indexed_collection, qdrant_client, user_a):
    outcome = retrieve.search(
        qdrant_client,
        "احنا اتفقنا على إيه مع العميل بخصوص تاريخ التسليم؟",
        user_a,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    assert outcome.pieces


@pytest.mark.integration
def test_keyword_search_finds_an_exact_number(indexed_collection, qdrant_client, user_b):
    """Exact figures are what meaning based search is weak at, so this exercises
    the keyword half of the hybrid search."""
    outcome = retrieve.search(
        qdrant_client,
        "6,200",
        user_b,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    assert any("6,200" in p.text_for_display for p in outcome.pieces)


@pytest.mark.integration
def test_each_phase_five_technique_can_be_turned_off_on_its_own(
    indexed_collection, qdrant_client, user_a
):
    """Phase 5 measures one technique at a time, which needs each to be separable.

    Every combination must still return results and still respect the filter.
    """
    switches = [
        "use_hybrid",
        "use_reranking",
        "use_query_rewriting",
        "use_parent_expansion",
        "use_date_filter",
    ]

    for switch in switches:
        # Rewriting stays off throughout, since it calls the language model and is
        # not what this test is about. The switch under test overrides it when it
        # happens to be the one being turned off.
        options = {"use_query_rewriting": False, switch: False}
        outcome = retrieve.search(
            qdrant_client,
            "what did we agree about the migration window?",
            user_a,
            collection_name=indexed_collection,
            **options,
        )
        assert outcome.pieces, f"turning off {switch} returned nothing at all"
        assert all(p.task_id.startswith("T-1") for p in outcome.pieces), (
            f"turning off {switch} leaked another identity's content"
        )


@pytest.mark.integration
def test_dense_only_search_still_works_as_the_phase_five_baseline(
    indexed_collection, qdrant_client, user_a
):
    outcome = retrieve.search(
        qdrant_client,
        "what did we agree about the migration window?",
        user_a,
        use_hybrid=False,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    assert outcome.pieces


@pytest.mark.integration
def test_re_running_ingestion_does_not_change_the_piece_count(
    indexed_collection, qdrant_client, fixture_tasks, fixture_chat
):
    before = collection.indexed_piece_count(qdrant_client, indexed_collection)

    pieces = []
    for task in fixture_tasks:
        pieces.extend(pipeline.build_pieces_for_task(task, fixture_chat.get(task.task_id, [])))
    indexer.index_pieces(qdrant_client, pieces, indexed_collection)

    after = collection.indexed_piece_count(qdrant_client, indexed_collection)
    assert after == before


@pytest.mark.integration
def test_a_date_question_restricts_results_to_that_period(
    indexed_collection, qdrant_client, user_a
):
    from datetime import date

    outcome = retrieve.search(
        qdrant_client,
        "what happened in March 2026?",
        user_a,
        use_query_rewriting=False,
        today=date(2026, 8, 12),
        collection_name=indexed_collection,
    )

    assert outcome.date_range is not None
    assert outcome.date_range.start.date() == date(2026, 3, 1)
    for piece in outcome.pieces:
        if piece.timestamp and not piece.added_by_expansion:
            assert piece.timestamp.month == 3
            assert piece.timestamp.year == 2026


def test_with_nothing_retrieved_the_answer_says_so_rather_than_inventing():
    """Nothing relevant at all is a real case the system must handle (Phase 7).

    No services are needed: with no content there is nothing to send to a model,
    and the response is a statement of fact about the filtered index.
    """
    from src.generate import answer

    generated = answer.generate_answer("what is the recipe for koshari?", [])

    assert generated.coverage == "none"
    assert "nothing in the tasks you have access to" in generated.answer.lower()
    assert generated.citations == []


@pytest.mark.integration
def test_an_off_topic_question_still_only_reaches_permitted_content(
    indexed_collection, qdrant_client, user_a
):
    """Search returns its nearest neighbours even for an unrelated question, so the
    filter must still hold on the results nobody expected to be returned."""
    outcome = retrieve.search(
        qdrant_client,
        "what is the recipe for koshari and who won the 1998 world cup?",
        user_a,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )

    assert all(piece.task_id.startswith("T-1") for piece in outcome.pieces)


@pytest.mark.integration
def test_parent_expansion_adds_surrounding_conversation(indexed_collection, qdrant_client, user_a):
    without = retrieve.search(
        qdrant_client,
        "the migration window was moved one week later",
        user_a,
        use_query_rewriting=False,
        use_parent_expansion=False,
        collection_name=indexed_collection,
    )
    with_expansion = retrieve.search(
        qdrant_client,
        "the migration window was moved one week later",
        user_a,
        use_query_rewriting=False,
        use_parent_expansion=True,
        collection_name=indexed_collection,
    )

    assert len(with_expansion.pieces) >= len(without.pieces)


# --- Routing. Needs the language model but not Qdrant. ---


@pytest.mark.integration
@pytest.mark.parametrize(
    "question,expected",
    [
        ("How many tasks did we close last month?", "counting"),
        ("كام تاسك خلصنا الشهر اللي فات؟", "counting"),
        ("List my open tasks", "counting"),
        ("عدد التاسكات المفتوحة", "counting"),
        ("How many tasks were delayed and what were the reasons?", "both"),
        ("كام تاسك اتأخرت وإيه أسبابها؟", "both"),
    ],
)
def test_router_sends_questions_to_the_correct_path_without_the_model(question, expected):
    """These patterns are unambiguous, so they are decided in code, not by the model."""
    from src.router import router

    assert router.route(question, use_model=False) == expected


@pytest.mark.integration
@pytest.mark.parametrize(
    "question",
    [
        "What did we agree with the client about the delivery date?",
        "احنا اتفقنا على إيه مع العميل؟",
        "Why was the delivery late?",
        "ليه التسليم اتأخر؟",
    ],
)
def test_router_sends_explanation_questions_to_search(question):
    from src.router import router

    assert router.route(question, use_model=False) == "search"
