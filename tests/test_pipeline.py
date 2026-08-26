"""End to end path tests, Appendix F.3.

Routing a question and confirming the right path actually executes. The model is
stubbed where its wording would be the thing under test rather than the wiring:
what these check is that a counting question reaches the database and a search
question reaches the index, with the privacy filter applied on both.
"""

from __future__ import annotations

import pytest

from src import pipeline
from src.sql import counting, scope
from tests.fixtures.build_test_db import build_test_db


@pytest.fixture
def engine(fixture_paths):
    tasks_path, _ = fixture_paths
    return build_test_db(tasks_path=tasks_path)


@pytest.fixture
def fixed_sql(monkeypatch):
    """Pin the generated SQL so the test measures the path, not the model's wording."""

    def generate(question: str, today=None) -> str:
        return "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'"

    monkeypatch.setattr(counting, "generate_sql", generate)


def test_a_counting_question_takes_the_sql_path(engine, fixed_sql, user_a):
    result = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=engine,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )

    assert result.route == "counting"
    assert result.sql_used is not None
    assert scope.has_permission_condition(result.sql_used)
    # Alice's five closed tasks, not the nine in the whole fixture set.
    assert result.answer.startswith("5")
    assert result.sql_criteria


def test_the_counting_path_is_scoped_to_the_person_asking(engine, fixed_sql, user_a, user_b):
    as_alice = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=engine,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )
    as_bassem = pipeline.ask(
        "How many tasks did we close?",
        user_b,
        engine=engine,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )

    assert as_alice.answer.startswith("5")
    assert as_bassem.answer.startswith("4")


def test_with_no_services_at_all_the_answer_says_it_found_nothing(user_a):
    """Neither path can run, so the honest response is that nothing was found,
    not an invented answer."""
    result = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=None,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )

    assert result.coverage == "none"
    assert "nothing in the tasks you have access to" in result.answer.lower()
    assert result.citations == []


def test_a_rejected_query_says_so_rather_than_reporting_a_number(engine, monkeypatch, user_a):
    """A model that writes a forbidden statement must not produce a figure."""
    monkeypatch.setattr(
        counting, "generate_sql", lambda question, today=None: "DELETE FROM TaskGroups"
    )

    result = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=engine,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )

    assert "could not work out a reliable number" in result.answer
    assert result.coverage == "none"
    assert result.log.sql_rejected_reason, "the real reason belongs in the log"


def test_the_reason_a_query_was_rejected_is_not_shown_to_the_person_asking(
    engine, monkeypatch, user_a
):
    """It describes our internals and gives them nothing to act on."""
    monkeypatch.setattr(
        counting, "generate_sql", lambda question, today=None: "DELETE FROM TaskGroups"
    )

    result = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=engine,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )

    for internal in ("FROM or JOIN", "forbidden keyword", "DELETE", "scoped", "SELECT"):
        assert internal not in result.answer, f"{internal!r} leaked into the answer"


@pytest.mark.integration
def test_a_search_question_takes_the_retrieval_path(
    indexed_collection, qdrant_client, monkeypatch, user_a
):
    from src.generate import answer as answer_module

    # Stub only the wording. The retrieval, filtering and citation building are real.
    monkeypatch.setattr(
        answer_module.llm,
        "generate",
        lambda *args, **kwargs: "The migration window was the weekend of the 20th.",
    )
    monkeypatch.setattr(answer_module.llm, "generate_json", lambda *a, **kw: {"supported": True})

    result = pipeline.ask(
        "What did we agree about the migration window?",
        user_a,
        qdrant=qdrant_client,
        engine=None,
        use_model_router=False,
        collection_name=indexed_collection,
        write_log=False,
    )

    assert result.route == "search"
    assert result.sql_used is None
    assert result.citations, "a search answer must cite the records behind it"
    assert result.retrieved_piece_ids
    assert all(c.task_id.startswith("T-1") for c in result.citations)


@pytest.mark.integration
def test_a_counting_question_falls_back_to_search_when_no_database_is_configured(
    indexed_collection, qdrant_client, monkeypatch, user_a
):
    """Without a database the counting path cannot run. The log must record that
    search ran, not counting, or a wrong answer is debugged against the wrong path."""
    from src.generate import answer as answer_module

    monkeypatch.setattr(answer_module.llm, "generate", lambda *a, **kw: "no figure available")
    monkeypatch.setattr(answer_module.llm, "generate_json", lambda *a, **kw: {"supported": True})

    result = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=None,
        qdrant=qdrant_client,
        use_model_router=False,
        collection_name=indexed_collection,
        write_log=False,
    )

    assert result.route == "search"
    assert result.log.route == "search"


@pytest.mark.integration
def test_a_search_question_from_the_wrong_identity_returns_no_citations(
    indexed_collection, qdrant_client, monkeypatch, user_a
):
    from src.generate import answer as answer_module

    monkeypatch.setattr(answer_module.llm, "generate", lambda *a, **kw: "irrelevant")
    monkeypatch.setattr(answer_module.llm, "generate_json", lambda *a, **kw: {"supported": True})

    result = pipeline.ask(
        "why was the ClientDelta delivery delayed?",
        user_a,
        qdrant=qdrant_client,
        engine=None,
        use_model_router=False,
        collection_name=indexed_collection,
        write_log=False,
    )

    # The investigation belongs only to Bassem, so none of it may be cited.
    assert not any(c.task_id == "T-2001" for c in result.citations)


# ------------------------------------------------- questions with nothing in them

# "?" spent 132 seconds embedding, retrieving, re-ranking and generating, and produced
# eight citations for a question that asked nothing. There is no answer to find, and
# eight sources for an empty question reads as the system inventing relevance.


@pytest.mark.parametrize("question", ["?", "   ", "...", "!!!", "a", ".", "،"])
def test_these_are_not_questions(question):
    assert not pipeline._has_a_question_in_it(question)


@pytest.mark.parametrize(
    "question",
    ["ايه؟", "مين؟", "ok", "how many tasks", "list my tasks", "متى؟"],
)
def test_these_are(question):
    """The bar is low on purpose: turning away a short real question is the worse error."""
    assert pipeline._has_a_question_in_it(question)


# ------------------------------------------------- a service being down or slow

# Raising leaves the person with a stack trace where an explanation belongs. A
# programming error must still raise, loudly, because turning one into a polite
# sentence is how a real defect goes unnoticed.


@pytest.mark.parametrize(
    "message",
    ["timed out", "Read timed out.", "connection refused", "Max retries exceeded"],
)
def test_a_service_failure_is_explained_rather_than_raised(message):
    assert pipeline._is_service_failure(RuntimeError(message))


@pytest.mark.parametrize(
    "message",
    ["'NoneType' object has no attribute 'text'", "list index out of range", "KeyError: 'title'"],
)
def test_a_programming_error_still_raises(message):
    assert not pipeline._is_service_failure(RuntimeError(message))
