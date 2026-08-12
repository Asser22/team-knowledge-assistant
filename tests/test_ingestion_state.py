"""Tests for the ingestion state record used by the health endpoint."""

from __future__ import annotations

from src.ingest import state


def test_no_state_file_reports_nothing_rather_than_guessing(tmp_path):
    path = tmp_path / "ingestion-state.json"
    assert state.last_run(path) is None
    assert state.last_run_finished_at(path) is None


def test_a_run_is_recorded_and_read_back(tmp_path, monkeypatch):
    path = tmp_path / "ingestion-state.json"
    monkeypatch.setattr(state, "STATE_PATH", path)

    state.record_run(pieces_indexed=42, tasks_read=20, seconds=3.14159)

    recorded = state.last_run(path)
    assert recorded["pieces_indexed"] == 42
    assert recorded["tasks_read"] == 20
    assert recorded["seconds"] == 3.1
    assert state.last_run_finished_at(path) is not None


def test_a_later_run_replaces_the_earlier_one(tmp_path, monkeypatch):
    path = tmp_path / "ingestion-state.json"
    monkeypatch.setattr(state, "STATE_PATH", path)

    state.record_run(pieces_indexed=1, tasks_read=1, seconds=1.0)
    first = state.last_run_finished_at(path)

    state.record_run(pieces_indexed=99, tasks_read=50, seconds=2.0)
    second = state.last_run_finished_at(path)

    assert state.last_run(path)["pieces_indexed"] == 99
    assert second >= first


def test_a_corrupt_state_file_reports_nothing_rather_than_raising(tmp_path):
    path = tmp_path / "ingestion-state.json"
    path.write_text("not json at all", encoding="utf-8")

    assert state.last_run(path) is None
    assert state.last_run_finished_at(path) is None
