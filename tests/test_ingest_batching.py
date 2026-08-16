"""Batched ingestion, and the paging underneath it.

Batching is what makes the full 165,838 task groups possible instead of only a
sample, because it bounds memory by the batch size rather than the data set size.
The risk it introduces is paging: if the order rows come back in is not fully
determined, a batch boundary silently skips some groups and repeats others. Nothing
errors, the counts still look plausible, and content is missing from the index.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.ingest.run import run_ingestion
from src.ingest.taskedin import TaskedInSource
from tests.test_taskedin_source import SCHEMA

GROUPS = 25


@pytest.fixture
def database(tmp_path):
    """Groups that all share one StartDate, which is what breaks naive paging.

    In the real data 68,000 groups share a date with at least one other, so this is
    the ordinary case rather than a contrived one.
    """
    path = tmp_path / "taskedin.db"
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.execute("INSERT INTO TaskStates VALUES (2, 'Completed')")
    for number in range(GROUPS):
        connection.execute(
            "INSERT INTO TaskGroups VALUES (?, ?, 'description', NULL, "
            "'2019-06-25 09:00:00', NULL, NULL, 4352, NULL, NULL, 0)",
            (number + 1, f"group {number + 1}"),
        )
        connection.execute(
            "INSERT INTO Tasks VALUES (?, ?, 4352, 2, '2019-07-01 09:00:00', NULL, 0)",
            (number + 1, number + 1),
        )
    connection.commit()
    connection.close()
    return path


def test_paging_returns_every_group_exactly_once(database):
    """The property that matters: pages tile the data set with no gap or overlap."""
    source = TaskedInSource(database)

    seen = []
    for offset in range(0, GROUPS, 4):
        seen.extend(t.task_id for t in source.tasks(limit=4, offset=offset))

    assert len(seen) == GROUPS, f"paging returned {len(seen)} groups, expected {GROUPS}"
    assert len(set(seen)) == GROUPS, "paging returned the same group more than once"
    assert set(seen) == {t.task_id for t in source.tasks()}


def test_an_offset_past_the_end_returns_nothing(database):
    assert TaskedInSource(database).tasks(limit=4, offset=GROUPS + 10) == []


def test_an_offset_without_a_limit_still_skips(database):
    source = TaskedInSource(database)
    assert len(source.tasks(offset=10)) == GROUPS - 10


@pytest.mark.integration
def test_a_batched_run_indexes_the_same_pieces_as_an_unbatched_one(database, qdrant_client):
    """Batch size is a memory choice. It must not change what ends up indexed."""
    one_batch = run_ingestion(
        TaskedInSource(database),
        collection_name="taskedin_batch_whole",
        full_rebuild=True,
        record_state=False,
        batch_size=1000,
    )
    many_batches = run_ingestion(
        TaskedInSource(database),
        collection_name="taskedin_batch_split",
        full_rebuild=True,
        record_state=False,
        batch_size=4,
    )

    assert one_batch.tasks_read == many_batches.tasks_read == GROUPS
    assert one_batch.pieces_indexed == many_batches.pieces_indexed

    def ids(name):
        points, _ = qdrant_client.scroll(name, limit=10_000, with_payload=False)
        return {p.id for p in points}

    assert ids("taskedin_batch_whole") == ids("taskedin_batch_split")

    for name in ("taskedin_batch_whole", "taskedin_batch_split"):
        qdrant_client.delete_collection(name)


@pytest.mark.integration
def test_the_limit_is_honoured_across_batch_boundaries(database, qdrant_client):
    """A limit smaller than the data but not a multiple of the batch size."""
    report = run_ingestion(
        TaskedInSource(database),
        collection_name="taskedin_batch_limit",
        full_rebuild=True,
        record_state=False,
        batch_size=4,
        limit=10,
    )

    assert report.tasks_read == 10, "the limit was overshot by a partial batch"
    qdrant_client.delete_collection("taskedin_batch_limit")
