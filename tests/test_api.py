"""API tests, Appendix E.

The identity rule is the most important thing tested here: the asking user comes
from the authenticated session, and any identity in the request body is ignored.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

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
