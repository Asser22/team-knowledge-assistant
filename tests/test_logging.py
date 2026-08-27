"""Request logging tests, Appendix G.

The log is what an audit examines and what debugging a wrong answer depends on.
Every field the plan lists must be present, and the executed SQL in particular
must be recorded after the permission condition is added, because that is the
evidence that scoping was applied.
"""

from __future__ import annotations

import json

import pytest

from src.logging.audit import RequestLog, detect_language, read_logs

# The exact field list from Appendix G.1.
REQUIRED_FIELDS = {
    "request_id",
    "timestamp",
    "user_id",
    "question",
    "detected_language",
    "route",
    "rewritten_queries",
    "date_filter",
    "retrieved_piece_ids",
    "reranked_piece_ids",
    "sql_generated",
    "sql_executed",
    "sql_rejected_reason",
    "coverage",
    "verification_passed",
    "duration_ms",
    "error",
}


def test_the_log_record_has_every_field_the_plan_lists():
    fields = set(RequestLog.model_fields)
    missing = REQUIRED_FIELDS - fields
    assert not missing, f"the log is missing fields required by Appendix G: {sorted(missing)}"


def test_a_log_line_is_written_and_can_be_read_back(tmp_path):
    entry = RequestLog(
        user_id="user_alice",
        question="احنا اتفقنا على إيه؟",
        detected_language="ar",
        route="search",
        retrieved_piece_ids=["p1", "p2"],
        reranked_piece_ids=["p1"],
        coverage="full",
    )

    path = entry.write(tmp_path)

    assert path.exists()
    written = json.loads(path.read_text(encoding="utf-8").strip())
    assert written["user_id"] == "user_alice"
    assert written["question"] == "احنا اتفقنا على إيه؟"  # Arabic survives the round trip
    assert written["retrieved_piece_ids"] == ["p1", "p2"]


def test_several_requests_append_rather_than_overwrite(tmp_path):
    for index in range(3):
        RequestLog(user_id="user_alice", question=f"question {index}").write(tmp_path)

    entries = read_logs(tmp_path)
    assert len(entries) == 3
    assert [e["question"] for e in entries] == ["question 0", "question 1", "question 2"]


def test_each_request_gets_its_own_identifier():
    first = RequestLog(user_id="user_alice", question="q")
    second = RequestLog(user_id="user_alice", question="q")
    assert first.request_id != second.request_id


def test_reading_logs_from_a_missing_folder_returns_nothing(tmp_path):
    assert read_logs(tmp_path / "does-not-exist") == []


def test_the_executed_sql_is_recorded_after_the_permission_condition_is_added(tmp_path, user_a):
    """This is the field an audit would examine (Appendix G.2)."""
    from src.sql import counting, scope
    from tests.fixtures.build_test_db import build_test_db

    engine = build_test_db()
    outcome = counting.answer_counting_question(
        engine,
        "how many?",
        user_a,
        generated_sql="SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'",
    )

    entry = RequestLog(
        user_id=user_a,
        question="how many?",
        route="counting",
        sql_generated=outcome.sql_generated,
        sql_executed=outcome.sql_executed,
    )
    entry.write(tmp_path)

    written = read_logs(tmp_path)[0]
    assert written["sql_generated"].startswith("SELECT COUNT(DISTINCT TaskGroups.Id)")
    assert scope.has_permission_condition(written["sql_executed"])


def test_a_rejected_query_records_why(tmp_path, user_a):
    from src.sql import counting
    from tests.fixtures.build_test_db import build_test_db

    engine = build_test_db()
    outcome = counting.answer_counting_question(
        engine, "delete everything", user_a, generated_sql="DROP TABLE TaskGroups"
    )

    entry = RequestLog(
        user_id=user_a,
        question="delete everything",
        sql_generated=outcome.sql_generated,
        sql_rejected_reason=outcome.rejected_reason,
    )
    entry.write(tmp_path)

    written = read_logs(tmp_path)[0]
    assert written["sql_executed"] is None
    assert written["sql_rejected_reason"]


def test_the_pipeline_writes_a_log_with_the_route_and_timing(tmp_path, monkeypatch, user_a):
    from src import pipeline
    from src.logging import audit

    monkeypatch.setattr(audit, "LOG_DIR", tmp_path)

    pipeline.ask("what did we agree?", user_a, engine=None, qdrant=None, use_model_router=False)

    entries = read_logs(tmp_path)
    assert len(entries) == 1
    assert entries[0]["user_id"] == user_a
    # "failed" and "rejected" belong here too. A request that could not reach a
    # service, or that was refused before either path ran, still has to leave a log
    # line: a refusal is exactly the thing somebody will want to look up afterwards.
    assert entries[0]["route"] in ("search", "counting", "both", "rejected", "explained", "failed")
    assert entries[0]["duration_ms"] >= 0
    assert entries[0]["error"] is None


def test_a_failing_request_records_the_error(tmp_path, monkeypatch, user_a):
    """A request that raised must still leave a log line, or the failure is invisible."""
    from src import pipeline
    from src.logging import audit
    from src.router import router

    monkeypatch.setattr(audit, "LOG_DIR", tmp_path)
    monkeypatch.setattr(
        router, "route", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("router exploded"))
    )

    with pytest.raises(RuntimeError):
        pipeline.ask("what did we agree?", user_a, engine=None, qdrant=None)

    entries = read_logs(tmp_path)
    assert len(entries) == 1
    assert "router exploded" in entries[0]["error"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("احنا اتفقنا على إيه مع العميل؟", "ar"),
        ("What did we agree with the client?", "en"),
        ("الـ read only mode هتفضل شغالة كام أسبوع بعد الـ migration؟", "mixed"),
    ],
)
def test_language_detection_labels_the_three_cases(text, expected):
    assert detect_language(text) == expected


def test_logs_are_written_inside_the_project_data_folder():
    """Logs contain company content, so they live with the data and are never sent
    to an external logging service (Appendix G.3)."""
    from src.config import PROJECT_ROOT
    from src.logging import audit

    assert audit.LOG_DIR.is_relative_to(PROJECT_ROOT / "data")


def test_the_log_records_what_our_code_changed_about_the_query(tmp_path):
    """Seven corrections can apply before a query runs.

    Without this the log shows the query that went in and the one that came out, and
    nothing about which rule moved it. A silently rewritten query is worse than a
    wrong one, because nobody can tell afterwards which of the two ran.
    """
    log = RequestLog(
        user_id="901",
        question="how many tasks have i completed",
        sql_generated="SELECT COUNT(*) FROM TaskGroups",
        sql_corrections=[
            "added the assignee condition, which the question asked for",
            "excluded deleted assignment rows",
        ],
    )
    path = log.write(tmp_path)
    written = json.loads(path.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert written["sql_corrections"] == [
        "added the assignee condition, which the question asked for",
        "excluded deleted assignment rows",
    ]


def test_a_query_nothing_touched_records_an_empty_list(tmp_path):
    log = RequestLog(user_id="901", question="how many tasks do i have")
    written = json.loads(log.write(tmp_path).read_text(encoding="utf-8").strip().splitlines()[-1])
    assert written["sql_corrections"] == []
