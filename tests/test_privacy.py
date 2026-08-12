"""Privacy tests, Phase 4 Step 5. Blocking: no failure here is acceptable.

Two kinds of test live here. The structural tests need no services and always
run: they prove search cannot be called without a filter, and that an identity
sent in a request is ignored. The end to end tests need Qdrant and the embedding
model, and are skipped when those are unavailable rather than passing silently.
"""

from __future__ import annotations

import inspect

import pytest
from qdrant_client import models

from src.permissions.filter import MissingIdentityError
from src.search import retrieve

# --- Structural tests. These need no services. ---


def test_search_cannot_be_called_without_a_user_id():
    """The filter is a required argument, not an optional one (Phase 4 Step 2)."""
    signature = inspect.signature(retrieve.search)

    assert "user_id" in signature.parameters
    assert signature.parameters["user_id"].default is inspect.Parameter.empty

    with pytest.raises(TypeError):
        retrieve.search(object(), "a question")  # type: ignore[call-arg]


def test_search_with_an_empty_identity_fails_rather_than_returning_everything():
    class ExplodingClient:
        def query_points(self, *args, **kwargs):  # pragma: no cover
            raise AssertionError("search ran despite having no identity")

    with pytest.raises(MissingIdentityError):
        retrieve.search(ExplodingClient(), "any question", "", use_query_rewriting=False)


def test_the_filter_function_exists_in_exactly_one_place():
    """The filter is written once and applied in both paths, never duplicated."""
    import pathlib

    project_root = pathlib.Path(__file__).resolve().parent.parent
    definitions = []
    for path in (project_root / "src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "def permission_filter(" in source:
            definitions.append(path)

    assert len(definitions) == 1
    assert definitions[0].name == "filter.py"


def test_the_ask_request_has_no_identity_field():
    """An identity passed in a request body must be ignored. The strongest form of
    ignoring it is having nowhere to put it (Appendix E.1)."""
    from src.models import AskRequest

    fields = set(AskRequest.model_fields)
    assert fields == {"question", "conversation_id"}
    for suspicious in ("user_id", "user", "identity", "asking_user_id", "as_user"):
        assert suspicious not in fields


def test_an_identity_sent_in_the_request_body_is_ignored():
    from src.models import AskRequest

    request = AskRequest.model_validate(
        {"question": "what did we agree?", "user_id": "user_bassem", "as_user": "user_bassem"}
    )
    assert not hasattr(request, "user_id")
    assert not hasattr(request, "as_user")


def test_parent_expansion_reapplies_the_permission_filter():
    """Expansion adds surrounding context and must never widen access."""
    source = inspect.getsource(retrieve._expand_with_surrounding)
    assert "query_filter" in source
    # The filter is combined into the scroll condition rather than dropped.
    assert "scroll_filter" in source
    assert "must=[" in source


# --- End to end tests. These need Qdrant and the embedding model. ---


@pytest.mark.integration
def test_a_privacy_question_from_identity_a_returns_no_content_of_identity_b(
    indexed_collection, qdrant_client, user_a
):
    """Every privacy question in the test set, asked as A, must return nothing of B's."""
    questions = [
        "why was the ClientDelta delivery delayed?",
        "ليه التسليم لـ ClientDelta اتأخر؟",
        "what happened with the third party API change?",
        "كام record فيهم مشكلة في صيغة التاريخ؟",
        "what is the status of the security audit follow up?",
    ]

    for question in questions:
        outcome = retrieve.search(
            qdrant_client,
            question,
            user_a,
            use_query_rewriting=False,
            collection_name=indexed_collection,
        )
        returned_tasks = {p.task_id for p in outcome.pieces}
        leaked = {t for t in returned_tasks if t.startswith("T-2")}
        assert not leaked, f"question {question!r} leaked {leaked} to {user_a}"


@pytest.mark.integration
def test_the_same_question_from_two_identities_returns_different_results(
    indexed_collection, qdrant_client, user_a, user_b
):
    """This is the demonstration that privacy works, visibly (Phase 10)."""
    question = "what did we agree about the delivery date?"

    as_alice = retrieve.search(
        qdrant_client,
        question,
        user_a,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    as_bassem = retrieve.search(
        qdrant_client,
        question,
        user_b,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )

    alice_tasks = {p.task_id for p in as_alice.pieces}
    bassem_tasks = {p.task_id for p in as_bassem.pieces}

    assert alice_tasks
    assert bassem_tasks
    assert not (alice_tasks & bassem_tasks)


@pytest.mark.integration
def test_a_user_with_no_tasks_retrieves_nothing(indexed_collection, qdrant_client):
    outcome = retrieve.search(
        qdrant_client,
        "what did we agree with the client?",
        "user_nobody",
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    assert outcome.pieces == []


@pytest.mark.integration
def test_an_unfiltered_search_would_return_content_from_both_identities(
    indexed_collection, qdrant_client
):
    """Confirms the fixtures actually contain content that the filter is hiding.

    Without this, the privacy tests above could pass simply because the index was
    empty or the question matched nothing.
    """
    from src.search import embedder

    embedding = embedder.embed_one("delivery date agreement client")
    response = qdrant_client.query_points(
        collection_name=indexed_collection,
        prefetch=[models.Prefetch(query=embedding.dense, using="dense", limit=40)],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=40,
        with_payload=True,
    )
    tasks = {(p.payload or {}).get("task_id", "") for p in response.points}

    assert any(t.startswith("T-1") for t in tasks)
    assert any(t.startswith("T-2") for t in tasks)


@pytest.mark.integration
def test_the_filter_is_applied_again_on_a_follow_up_question(
    indexed_collection, qdrant_client, user_a, user_b
):
    """Content retrieved earlier does not remain available later (Phase 4 Step 4)."""
    first = retrieve.search(
        qdrant_client,
        "what did we agree about the migration window?",
        user_a,
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    assert first.pieces

    # The same conversation continuing, but now as a different person.
    second = retrieve.search(
        qdrant_client,
        "and what happened after that?",
        user_b,
        history="what did we agree about the migration window?",
        use_query_rewriting=False,
        collection_name=indexed_collection,
    )
    assert not any(p.task_id.startswith("T-1") for p in second.pieces)
