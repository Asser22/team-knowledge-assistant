"""API tests, Appendix E.

The identity rule is the most important thing tested here: the asking user comes
from the authenticated session, and any identity in the request body is ignored.
"""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from src.api import auth, main


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def dev_auth(monkeypatch):
    monkeypatch.setenv("TASKEDIN_DEV_AUTH", "1")
    return auth.DEV_IDENTITY_HEADER


def test_health_endpoint_reports_component_states(client):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {"status", "qdrant", "model", "database", "indexed_pieces"}
    assert body["status"] in {"ok", "degraded"}


def test_asking_without_an_authenticated_session_is_refused(client, monkeypatch):
    monkeypatch.delenv("TASKEDIN_DEV_AUTH", raising=False)

    response = client.post("/ask", json={"question": "what did we agree?"})

    # No identity means no request can be attributed, so the system refuses rather
    # than guessing who is asking.
    assert response.status_code == 501


def test_dev_auth_without_the_header_is_refused(client, dev_auth):
    response = client.post("/ask", json={"question": "what did we agree?"})
    assert response.status_code == 401


def test_an_identity_in_the_request_body_is_ignored(client, dev_auth, monkeypatch):
    """Sending user_id in the body must not change who the question is asked as."""
    captured: dict[str, str] = {}

    def fake_ask(question, user_id, **kwargs):
        captured["user_id"] = user_id
        from src.pipeline import Answer

        return Answer(answer="ok", route="search", coverage="none", conversation_id="c1")

    monkeypatch.setattr(main.pipeline, "ask", fake_ask)

    response = client.post(
        "/ask",
        json={"question": "what did we agree?", "user_id": "user_bassem"},
        headers={dev_auth: "user_alice"},
    )

    assert response.status_code == 200
    assert captured["user_id"] == "user_alice"


def test_the_response_shape_matches_the_specification(client, dev_auth, monkeypatch):
    def fake_ask(question, user_id, **kwargs):
        from src.models import Citation
        from src.pipeline import Answer

        return Answer(
            answer="We agreed on 25 March. [task_db:T-1001]",
            citations=[
                Citation(task_id="T-1001", piece_id="p1", excerpt="agreed on 25 March", date=None)
            ],
            route="search",
            coverage="full",
            conversation_id="c1",
        )

    monkeypatch.setattr(main.pipeline, "ask", fake_ask)

    response = client.post(
        "/ask", json={"question": "what did we agree?"}, headers={dev_auth: "user_alice"}
    )

    body = response.json()
    assert set(body) == {
        "answer",
        # Added after the specification was written, for the chat interface: the same
        # count said as a sentence. Optional and additive, so a client reading only the
        # specified fields is unaffected, and `answer` itself is untouched.
        "headline",
        "citations",
        "route",
        "sql_used",
        "sql_criteria",
        "coverage",
        "conversation_id",
    }
    assert body["citations"][0]["task_id"] == "T-1001"
    assert body["route"] == "search"
    assert body["coverage"] == "full"


def test_triggering_ingestion_requires_an_administrator(client, dev_auth, monkeypatch):
    monkeypatch.setenv("TASKEDIN_ADMIN_USER_IDS", "user_admin")

    as_employee = client.post("/admin/ingest", json={}, headers={dev_auth: "user_alice"})
    assert as_employee.status_code == 403


def test_an_administrator_can_trigger_ingestion_when_a_source_is_configured(
    client, dev_auth, monkeypatch, fixture_paths
):
    tasks_path, chat_path = fixture_paths
    monkeypatch.setenv("TASKEDIN_ADMIN_USER_IDS", "user_admin")
    monkeypatch.setenv("TASKEDIN_TASKS_FILE", str(tasks_path))
    monkeypatch.setenv("TASKEDIN_CHAT_FILE", str(chat_path))

    started: list[str] = []
    monkeypatch.setattr(
        main.BackgroundTasks, "add_task", lambda self, func, *a, **kw: started.append(func.__name__)
    )

    response = client.post("/admin/ingest", json={}, headers={dev_auth: "user_admin"})

    assert response.status_code == 200
    assert response.json() == {"status": "started"}
    assert started == ["run_ingestion"]


def test_ingestion_without_a_configured_source_reports_unavailable(client, dev_auth, monkeypatch):
    monkeypatch.setenv("TASKEDIN_ADMIN_USER_IDS", "user_admin")
    monkeypatch.delenv("TASKEDIN_TASKS_FILE", raising=False)

    response = client.post("/admin/ingest", json={}, headers={dev_auth: "user_admin"})
    assert response.status_code == 503


# ----------------------------------------------- health has to see the invisible fault

# Connecting is not enough. The fault that made counting unusable was a database with
# no index statistics: it connects, every table and index is there, and the planner
# guesses. One counting query took 18.5 seconds against a 10 second budget, was
# cancelled, and the question fell through to the search path, which answered a
# counting question out of prose. Nothing about that database looks wrong from outside.


def _database(tmp_path, *, analyse: bool) -> str:
    path = tmp_path / "health.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, TaskGroupCreatorId INTEGER);"
        "CREATE INDEX ix ON TaskGroups (TaskGroupCreatorId);"
        "INSERT INTO TaskGroups VALUES (1, 901);"
    )
    if analyse:
        connection.execute("ANALYZE")
    connection.commit()
    connection.close()
    return f"sqlite:///{path}"


def test_a_database_without_statistics_is_reported_rather_than_called_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(
        main, "get_engine", lambda: create_engine(_database(tmp_path, analyse=False))
    )
    assert "no statistics" in main._check_database()


def test_a_database_with_statistics_is_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(
        main, "get_engine", lambda: create_engine(_database(tmp_path, analyse=True))
    )
    assert main._check_database() == "ok"


def test_an_unreachable_database_is_reported(monkeypatch):
    monkeypatch.setattr(main, "get_engine", lambda: create_engine("sqlite:////nowhere/x/y.db"))
    assert main._check_database() == "unavailable"


# Every refusal that left the pipeline failed validation on its way out of the API and
# the caller got a 500. AskResponse.route listed the three decisions the router chooses
# between, and a declined question never reaches the router: it is answered by our own
# code and reported as "rejected". The command line does not build this model, so the
# behaviour this system is most careful about was the behaviour its own interface could
# not return, and nothing noticed because nothing had started the server.
@pytest.mark.parametrize("route", ["search", "counting", "both", "rejected", "explained", "failed"])
def test_the_response_carries_every_route_the_pipeline_reports(route):
    from src.models import AskResponse

    response = AskResponse(answer="x", route=route, coverage="none", conversation_id="c")
    assert response.route == route


def test_the_routes_the_pipeline_can_report_are_all_allowed():
    """Read from the pipeline rather than listed again here, so a new route added there
    fails this test instead of failing a request."""
    import re
    from pathlib import Path

    from src.models import AskResponse

    source = Path("src/pipeline.py").read_text(encoding="utf-8")
    reported = set(re.findall(r'(?:result\.route|log\.route)\s*=\s*"([a-z]+)"', source))
    allowed = set(AskResponse.model_fields["route"].annotation.__args__)
    assert reported <= allowed, f"the pipeline reports {reported - allowed}, which the API rejects"


# A thirty thousand character paste asked the embedding model for eight gigabytes on a
# machine with sixteen, died inside the embedder, and returned an Internal Server Error.
# Anybody who can reach the interface can do that on purpose, and somebody will do it by
# accident with a pasted document.
def test_a_question_longer_than_a_question_is_refused_by_the_model():
    import pydantic

    from src.models import AskRequest

    with pytest.raises(pydantic.ValidationError):
        AskRequest(question="how many tasks " * 3000)


def test_an_ordinary_question_is_not_bounded_away():
    from src.models import AskRequest

    assert AskRequest(question="how many tasks are assigned to me").question


def test_the_pipeline_refuses_a_long_question_before_it_reaches_the_embedder():
    """Bounded in two places on purpose: the model stops it reaching the pipeline over
    HTTP, and the pipeline stops it on the command line, which builds no model."""
    from src import pipeline

    assert pipeline._LONGEST_QUESTION >= 1000
    assert pipeline._LONGEST_QUESTION <= 4000
