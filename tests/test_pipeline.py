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


def test_with_no_services_at_all_it_says_it_could_not_look(user_a):
    """Not that it looked and found nothing, which is what it used to say.

    That is the shape of failure this whole system has been fixed for. With no
    database a counting question fell through to search and reported that the records
    do not contain the number; with neither service it reported that nothing matched.
    Both are statements about the data, made by a system that never reached the data,
    and both are indistinguishable from a real answer.
    """
    result = pipeline.ask(
        "How many tasks did we close?",
        user_a,
        engine=None,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )

    assert result.route == "failed"
    assert result.coverage == "none"
    assert "not available" in result.answer.lower()
    assert result.citations == []


def test_that_answer_makes_no_claim_about_the_person_s_tasks(user_a):
    """The wording matters as much as the route: it must not read as a finding."""
    result = pipeline.ask(
        "How many tasks are assigned to me?",
        user_a,
        engine=None,
        qdrant=None,
        use_model_router=False,
        write_log=False,
    )
    lowered = result.answer.lower()
    for claim in ("do not contain", "nothing in the tasks", "no records", "found no"):
        assert claim not in lowered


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
def test_a_counting_question_with_no_database_is_not_answered_from_prose(
    indexed_collection, qdrant_client, monkeypatch, user_a
):
    """This asserted the opposite, and the opposite was wrong.

    It required the question to fall back to search, on the reasoning that a worse
    answer beats no answer. That holds when the database is there and one query
    failed. It does not hold when there is no database: search then reported that the
    records do not contain the number, which is a finding about records the system
    never reached, and it reads exactly like a real answer.

    The log still has to say which path ran, which was the other half of the original
    point and is why this test existed.
    """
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

    assert result.route == "failed"
    assert result.log.route == "failed"
    assert "database is not available" in result.answer
    lowered = result.answer.lower()
    for claim in ("do not contain", "nothing in the tasks", "no figure available"):
        assert claim not in lowered


@pytest.mark.integration
def test_a_search_question_with_no_database_still_works(
    indexed_collection, qdrant_client, monkeypatch, user_a
):
    """The database is not needed to read records, so its absence must not block this."""
    from src.generate import answer as answer_module

    monkeypatch.setattr(answer_module.llm, "generate", lambda *a, **kw: "an answer from records")
    monkeypatch.setattr(answer_module.llm, "generate_json", lambda *a, **kw: {"supported": True})

    result = pipeline.ask(
        "What was decided about the contract?",
        user_a,
        engine=None,
        qdrant=qdrant_client,
        use_model_router=False,
        collection_name=indexed_collection,
        write_log=False,
    )

    assert result.route == "search"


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


# ------------------------------------------ a missing service is not a finding

# Falling back to the other path is right when the service is present and one query
# failed. It is never right when the service is absent: a counting question with no
# database reached the search path and reported that the records do not contain the
# number, and a search question with no index reported that nothing matched. Both are
# findings about the data from a system that never reached it.


@pytest.mark.parametrize(
    ("route", "expected"),
    [("counting", "database is not available"), ("both", "database is not available")],
)
def test_a_counting_question_with_no_database_says_so(route, expected):
    assert expected in pipeline._missing_service(route, None, object())


@pytest.mark.parametrize("route", ["search", "both"])
def test_a_search_question_with_no_index_says_so(route):
    assert "index is not available" in pipeline._missing_service(route, object(), None)


@pytest.mark.parametrize(
    ("route", "engine", "qdrant"),
    [("counting", object(), None), ("search", None, object()), ("both", object(), object())],
)
def test_a_route_whose_service_is_present_is_not_blocked(route, engine, qdrant):
    assert pipeline._missing_service(route, engine, qdrant) is None


@pytest.mark.parametrize("message", [pipeline._NO_DATABASE, pipeline._NO_INDEX])
def test_neither_message_reads_as_a_finding_about_the_tasks(message):
    lowered = message.lower()
    assert "fault in the system" in lowered
    for claim in ("do not contain", "nothing in the tasks", "found no", "you have no"):
        assert claim not in lowered


# With the vector store stopped, a question came back saying it was not answered
# because of "[Errno 61] Connection refused". True, unhelpful, and arriving at the
# moment somebody most needs to know what to do about it.
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            ConnectionRefusedError("[Errno 61] Connection refused"),
            "search index could not be reached",
        ),
        (
            RuntimeError("collection x does not exist in this vector store"),
            "does not have that collection",
        ),
        (TimeoutError("read timed out"), "took too long"),
        (RuntimeError("no slots available"), "busy with another question"),
    ],
)
def test_a_service_failure_is_said_in_plain_words(error, expected):
    from src.pipeline import _in_plain_words

    assert expected in _in_plain_words(error)


def test_a_failure_nobody_anticipated_is_repeated_as_it_came():
    """Better a technical sentence than a wrong reassuring one: an unrecognised failure
    is one nobody has decided how to describe, and inventing a description hides it."""
    from src.pipeline import _in_plain_words

    assert _in_plain_words(ValueError("something new")) == "something new"
