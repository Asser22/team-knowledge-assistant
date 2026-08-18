"""Tests for the ingestion entry point.

This is the first thing that runs against real data, and until now it was only ever
inspected by tests rather than executed by them. The field map in particular parses
input a person types, on the step where a mistake is most likely.
"""

from __future__ import annotations

import json

import pytest

from src.ingest import run

# --- The field map, typed by hand or written to a file ---


def test_a_mapping_given_inline_is_parsed():
    mapping = run._load_field_map('{"id": "task_id", "owner": "creator_id"}')
    assert mapping == {"id": "task_id", "owner": "creator_id"}


def test_a_mapping_given_as_a_file_is_read(tmp_path):
    """A real mapping has a dozen entries and belongs in a file."""
    path = tmp_path / "field-map.json"
    path.write_text(json.dumps({"id": "task_id", "name": "title"}), encoding="utf-8")

    assert run._load_field_map(str(path)) == {"id": "task_id", "name": "title"}


def test_no_mapping_means_the_export_already_uses_the_internal_names():
    assert run._load_field_map(None) == {}
    assert run._load_field_map("") == {}


def test_malformed_json_stops_with_a_readable_message():
    """A typo in a mapping typed on the command line should not produce a stack trace
    from somewhere deep in the pipeline."""
    with pytest.raises(SystemExit, match="not valid JSON"):
        run._load_field_map('{"id": task_id}')


def test_a_mapping_that_is_not_an_object_is_refused():
    with pytest.raises(SystemExit, match="must be an object"):
        run._load_field_map('["id", "task_id"]')


def test_values_are_coerced_to_strings():
    """YAML or JSON written by hand can produce numbers where names are meant."""
    assert run._load_field_map('{"1": 2}') == {"1": "2"}


# --- run_ingestion itself. Needs Qdrant, so these are integration tests. ---


@pytest.mark.integration
def test_ingestion_reads_builds_and_indexes(qdrant_client, fixture_paths):
    """The whole orchestration, executed rather than inspected."""
    tasks_path, chat_path = fixture_paths
    from src.ingest import extract

    report = run.run_ingestion(
        extract.FileSource(tasks_path, chat_path),
        collection_name="taskedin_run_test",
        full_rebuild=True,
        record_state=False,
    )

    assert report.tasks_read == 20
    assert report.pieces_built > 20, "chat should add pieces beyond one per task"
    assert report.pieces_indexed == report.pieces_built
    assert report.seconds > 0
    assert "pieces indexed" in report.summary()


@pytest.mark.integration
def test_re_running_ingestion_does_not_grow_the_index(qdrant_client, fixture_paths):
    """Stable piece ids mean a second run updates rather than duplicates. Phase 2
    checks this, and it is the difference between an index that can be refreshed and
    one that has to be rebuilt."""
    tasks_path, chat_path = fixture_paths
    from src.ingest import extract
    from src.search import collection

    source = extract.FileSource(tasks_path, chat_path)

    run.run_ingestion(
        source, collection_name="taskedin_rerun_test", full_rebuild=True, record_state=False
    )
    after_first = collection.indexed_piece_count(qdrant_client, "taskedin_rerun_test")

    run.run_ingestion(source, collection_name="taskedin_rerun_test", record_state=False)
    after_second = collection.indexed_piece_count(qdrant_client, "taskedin_rerun_test")

    assert after_second == after_first


@pytest.mark.integration
def test_the_limit_is_respected_so_early_phases_stay_small(qdrant_client, fixture_paths):
    """Ground rule 7: every phase works on a small slice until Phase 9."""
    tasks_path, chat_path = fixture_paths
    from src.ingest import extract

    report = run.run_ingestion(
        extract.FileSource(tasks_path, chat_path),
        limit=5,
        collection_name="taskedin_limit_test",
        full_rebuild=True,
        record_state=False,
    )

    assert report.tasks_read == 5


@pytest.mark.integration
def test_a_since_date_makes_the_run_incremental(qdrant_client, fixture_paths):
    """After the first full run, only changed records are processed."""
    from datetime import datetime

    tasks_path, chat_path = fixture_paths
    from src.ingest import extract

    report = run.run_ingestion(
        extract.FileSource(tasks_path, chat_path),
        since=datetime(2027, 1, 1),  # later than every fixture record
        collection_name="taskedin_since_test",
        full_rebuild=True,
        record_state=False,
    )

    assert report.tasks_read == 0
    assert report.pieces_indexed == 0


@pytest.mark.integration
def test_ingestion_records_when_it_last_ran(qdrant_client, fixture_paths, tmp_path, monkeypatch):
    """The health endpoint reports this, so it has to be written."""
    tasks_path, chat_path = fixture_paths
    from src.ingest import extract, state

    monkeypatch.setattr(state, "STATE_PATH", tmp_path / "ingestion-state.json")

    run.run_ingestion(
        extract.FileSource(tasks_path, chat_path),
        limit=2,
        collection_name="taskedin_state_test",
        full_rebuild=True,
    )

    recorded = state.last_run(tmp_path / "ingestion-state.json")
    assert recorded is not None
    assert recorded["tasks_read"] == 2
    assert recorded["pieces_indexed"] > 0


def test_the_fixtures_target_names_its_own_collection():
    """`make ingest-fixtures` runs --full-rebuild, so the collection it writes to is a
    destructive choice, not a cosmetic one.

    It passed no --collection for months. That was harmless only while config.yaml
    named a collection nothing ever built; once the configured name became the real
    corpus, running the fixtures target would have dropped 290,903 pieces and replaced
    them with twenty invented ones. The target is pinned to its own collection and this
    fails if that is ever removed.
    """
    from pathlib import Path

    makefile = (Path(__file__).resolve().parent.parent / "Makefile").read_text()
    target = makefile[makefile.index("ingest-fixtures:") :]
    target = target[: target.index("\n\n")]

    assert "--collection" in target, "the fixtures target must name a collection"
    assert "--full-rebuild" in target
    assert "FIXTURES_COLLECTION" in target
    assert "taskedin_full" not in target
