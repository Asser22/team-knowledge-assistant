"""The streaming endpoint, and the identity list the development interface reads.

The stream exists so a forty second wait is not a blank screen. It must answer exactly
as /ask does: it is the same pipeline call, narrated, and nothing about the answer may
depend on whether anybody was listening.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from src.api import auth, main
from src.models import Citation
from src.pipeline import Answer


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def dev_auth(monkeypatch):
    monkeypatch.setenv("TASKEDIN_DEV_AUTH", "1")
    return auth.DEV_IDENTITY_HEADER


def _events(response) -> list[dict]:
    return [
        json.loads(line[len("data: ") :])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def _counting_answer(question, user_id, **kwargs):
    for stage in ("reading", "routing", "writing", "correcting", "running"):
        if kwargs.get("on_stage"):
            kwargs["on_stage"](stage)
    return Answer(
        answer="873\n\nCounted: tasks assigned to you; deleted rows excluded",
        route="counting",
        coverage="full",
        conversation_id="c1",
        sql_criteria="tasks assigned to you; deleted rows excluded",
        sql_used="SELECT COUNT(*) FROM TaskGroups",
    )


class TestStreamedAnswerCase:
    def test_the_stages_arrive_before_the_answer(self, client, dev_auth, monkeypatch):
        monkeypatch.setattr(main.pipeline, "ask", _counting_answer)

        response = client.post(
            "/ask/stream", json={"question": "how many?"}, headers={dev_auth: "u1"}
        )

        assert response.status_code == 200
        events = _events(response)
        assert events[-1]["type"] == "answer"
        assert all(e["type"] == "stage" for e in events[:-1])

    def test_every_stage_is_named_in_words_rather_than_by_its_internal_name(
        self, client, dev_auth, monkeypatch
    ):
        monkeypatch.setattr(main.pipeline, "ask", _counting_answer)

        response = client.post(
            "/ask/stream", json={"question": "how many?"}, headers={dev_auth: "u1"}
        )

        stages = [e for e in _events(response) if e["type"] == "stage"]
        assert stages
        for stage in stages:
            assert stage["label"] != stage["stage"]
            assert stage["label"][0].isupper()

    def test_a_stage_the_interface_has_no_wording_for_is_not_sent(
        self, client, dev_auth, monkeypatch
    ):
        def announces_something_unknown(question, user_id, **kwargs):
            kwargs["on_stage"]("reading")
            kwargs["on_stage"]("a stage added later with no label")
            return _counting_answer(question, user_id)

        monkeypatch.setattr(main.pipeline, "ask", announces_something_unknown)

        response = client.post(
            "/ask/stream", json={"question": "how many?"}, headers={dev_auth: "u1"}
        )

        sent = [e["stage"] for e in _events(response) if e["type"] == "stage"]
        assert sent == ["reading"]

    def test_the_streamed_answer_carries_the_sentence_for_the_figure(
        self, client, dev_auth, monkeypatch
    ):
        monkeypatch.setattr(main.pipeline, "ask", _counting_answer)

        response = client.post(
            "/ask/stream", json={"question": "how many?"}, headers={dev_auth: "u1"}
        )

        answer = _events(response)[-1]["answer"]
        assert answer["headline"] == "You have 873 tasks assigned to you."
        # The answer itself is untouched, because the command line and both evaluation
        # suites read the figure from its first line.
        assert answer["answer"].splitlines()[0] == "873"

    def test_a_search_answer_has_no_sentence_and_keeps_its_citations(
        self, client, dev_auth, monkeypatch
    ):
        def searched(question, user_id, **kwargs):
            return Answer(
                answer="We agreed on 25 March. [task_db:T-1001]",
                citations=[
                    Citation(task_id="T-1001", piece_id="p1", excerpt="25 March", date=None)
                ],
                route="search",
                coverage="full",
                conversation_id="c1",
            )

        monkeypatch.setattr(main.pipeline, "ask", searched)

        response = client.post(
            "/ask/stream", json={"question": "what did we agree?"}, headers={dev_auth: "u1"}
        )

        answer = _events(response)[-1]["answer"]
        assert answer["headline"] is None
        assert answer["citations"][0]["task_id"] == "T-1001"

    def test_a_failure_after_the_stream_has_started_is_reported_in_it(
        self, client, dev_auth, monkeypatch
    ):
        # The status code is already sent by then, so a raised exception would end the
        # response with nothing in it and the page would show no reason at all.
        def breaks(question, user_id, **kwargs):
            kwargs["on_stage"]("reading")
            raise RuntimeError("the model went away")

        monkeypatch.setattr(main.pipeline, "ask", breaks)

        response = client.post(
            "/ask/stream", json={"question": "how many?"}, headers={dev_auth: "u1"}
        )

        last = _events(response)[-1]
        assert last["type"] == "failed"
        assert "the model went away" in last["message"]

    def test_the_identity_is_never_taken_from_the_request_body(self, client, dev_auth, monkeypatch):
        seen = {}

        def remember(question, user_id, **kwargs):
            seen["user_id"] = user_id
            return _counting_answer(question, user_id)

        monkeypatch.setattr(main.pipeline, "ask", remember)

        client.post(
            "/ask/stream",
            json={"question": "how many?", "user_id": "somebody_else"},
            headers={dev_auth: "u1"},
        )

        assert seen["user_id"] == "u1"

    def test_streaming_without_an_authenticated_session_is_refused(self, client, monkeypatch):
        monkeypatch.delenv("TASKEDIN_DEV_AUTH", raising=False)

        response = client.post("/ask/stream", json={"question": "how many?"})

        assert response.status_code == 501


class TestDemonstrationIdentitiesCase:
    def test_the_list_is_not_served_when_development_auth_is_off(self, client, monkeypatch):
        # It exists for the development interface only. With real login there is one
        # identity, the caller's own, and nothing to list.
        monkeypatch.delenv("TASKEDIN_DEV_AUTH", raising=False)

        assert client.get("/identities").status_code == 404

    def test_no_database_gives_an_empty_list_rather_than_an_error(
        self, client, dev_auth, monkeypatch
    ):
        monkeypatch.setattr(main, "get_engine", lambda: None)

        response = client.get("/identities")

        assert response.status_code == 200
        assert response.json() == {"identities": []}
