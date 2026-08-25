"""Ingestion entry point.

    python -m src.ingest.run --limit 500
    python -m src.ingest.run --since 2026-08-01
    python -m src.ingest.run --full-rebuild

Runs as a background job. After the first full run it only processes records that
are new or changed, so updating is quick.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from src.ingest import extract, indexer, pipeline, state
from src.search import collection

# Task groups read, built and indexed per batch. Small enough that memory stays flat
# on an 8GB machine, large enough that the per-batch overhead does not dominate.
DEFAULT_BATCH_SIZE = 500


@dataclass
class IngestionReport:
    tasks_read: int = 0
    pieces_built: int = 0
    pieces_indexed: int = 0
    seconds: float = 0.0

    def summary(self) -> str:
        return (
            f"tasks read: {self.tasks_read}, pieces built: {self.pieces_built}, "
            f"pieces indexed: {self.pieces_indexed}, took {self.seconds:.1f}s"
        )


def run_ingestion(
    source: extract.DataSource,
    chat_source: extract.DataSource | None = None,
    since: datetime | None = None,
    limit: int | None = None,
    full_rebuild: bool = False,
    collection_name: str | None = None,
    record_state: bool = True,
    batch_size: int = DEFAULT_BATCH_SIZE,
    progress: bool = False,
) -> IngestionReport:
    """Read, build and index, a batch of task groups at a time.

    Batching is what makes the full data set possible rather than only a sample.
    Reading every group and building every piece before indexing anything holds the
    whole data set in memory at once: 165,838 groups produce roughly as many pieces,
    and the machine runs out long before the end. Working in batches bounds memory
    by batch_size instead, so a run of any length costs the same.
    """
    started = time.monotonic()
    report = IngestionReport()

    client = collection.get_client()
    name = collection.create_collection(client, collection_name, recreate=full_rebuild)
    chat_provider = chat_source or source

    offset = 0
    while limit is None or report.tasks_read < limit:
        want = batch_size if limit is None else min(batch_size, limit - report.tasks_read)
        tasks = source.tasks(since=since, limit=want, offset=offset)
        if not tasks:
            break

        chat_by_task = chat_provider.chat_for_tasks([t.task_id for t in tasks])

        pieces = []
        for task in tasks:
            pieces.extend(pipeline.build_pieces_for_task(task, chat_by_task.get(task.task_id, [])))

        report.tasks_read += len(tasks)
        report.pieces_built += len(pieces)
        report.pieces_indexed += indexer.index_pieces(client, pieces, name)
        offset += len(tasks)

        if progress:
            rate = report.tasks_read / max(time.monotonic() - started, 1e-9)
            print(
                f"  {report.tasks_read} groups, {report.pieces_indexed} pieces, "
                f"{rate:.1f} groups/s",
                flush=True,
            )

        # A short final batch means the source is exhausted, so stop rather than
        # asking for another empty page.
        if len(tasks) < want:
            break

    report.seconds = time.monotonic() - started

    if record_state and report.tasks_read:
        state.record_run(report.pieces_indexed, report.tasks_read, report.seconds)

    return report


def _load_field_map(value: str | None) -> dict[str, str]:
    """Accept the mapping inline or as a file, since a real one gets long."""
    if not value:
        return {}

    candidate = Path(value)
    text = candidate.read_text(encoding="utf-8") if candidate.exists() else value
    try:
        mapping = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"--field-map is not valid JSON: {exc}") from exc

    if not isinstance(mapping, dict):
        raise SystemExit("--field-map must be an object of export name to internal name")
    return {str(k): str(v) for k, v in mapping.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the TaskedIn chatbot ingestion pipeline")
    parser.add_argument("--taskedin-db", help="The loaded TaskedIn database, e.g. data/taskedin.db")
    parser.add_argument(
        "--include-reporters",
        action="store_true",
        help="Treat being a reporter on a task as granting read access. Off by default; "
        "see docs/03-phase0-data-summary.md question 1",
    )
    parser.add_argument("--tasks-file", help="Task export: JSON, JSONL, CSV, TSV, or Excel")
    parser.add_argument("--chat-file", help="Chat export, same formats")
    parser.add_argument(
        "--field-map",
        help=(
            "Rename export columns to the internal names, as JSON or a file path. "
            'For example: \'{"id": "task_id", "owner": "creator_id"}\'. '
            "scripts/explore_data.py drafts this for you."
        ),
    )
    parser.add_argument("--chat-field-map", help="The same, for the chat export")
    parser.add_argument("--since", help="Only process records changed on or after this date")
    parser.add_argument(
        "--since-last-run",
        action="store_true",
        help="Process everything changed since the previous run finished. This is the "
        "form a scheduled job should use: the watermark comes from the recorded run "
        "rather than from a date somebody has to remember to update",
    )
    parser.add_argument("--limit", type=int, help="Maximum number of tasks to process")
    parser.add_argument(
        "--full-rebuild",
        action="store_true",
        help="Delete and recreate the collection before loading",
    )
    parser.add_argument("--collection", help="Override the collection name")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Task groups per batch (default {DEFAULT_BATCH_SIZE}). Bounds memory: "
        "a full run costs the same as a small one",
    )
    parser.add_argument("--progress", action="store_true", help="Report progress after every batch")
    args = parser.parse_args()

    if not args.taskedin_db and not args.tasks_file:
        parser.error(
            "give either --taskedin-db (the loaded TaskedIn database) or --tasks-file "
            "(a flat export). Load a SQL Server dump first with "
            "python -m scripts.load_sqlserver_dump"
        )

    if args.taskedin_db:
        from src.ingest.taskedin import TaskedInSource

        source = TaskedInSource(args.taskedin_db, include_reporters=args.include_reporters)
    else:
        source = extract.FileSource(
            args.tasks_file,
            args.chat_file,
            field_map=_load_field_map(args.field_map),
            chat_field_map=_load_field_map(args.chat_field_map),
        )
    if args.since and args.since_last_run:
        parser.error("give either --since or --since-last-run, not both")

    since = datetime.fromisoformat(args.since) if args.since else None
    if args.since_last_run:
        previous = state.last_run()
        if previous is None:
            parser.error(
                "no previous run is recorded, so there is no watermark to work from. "
                "Run once without --since-last-run first"
            )
        # The moment the previous run finished, not the moment it started. A task
        # changed while that run was in progress may or may not have been read, so it
        # is processed again; ingestion is idempotent because piece ids are derived
        # from the source ids, and re-processing a task rewrites its pieces in place.
        since = datetime.fromisoformat(previous["finished_at"]).replace(tzinfo=None)
        print(f"processing everything changed since {since.isoformat(sep=' ')}")

    report = run_ingestion(
        source,
        since=since,
        limit=args.limit,
        full_rebuild=args.full_rebuild,
        collection_name=args.collection,
        batch_size=args.batch_size,
        progress=args.progress,
    )
    print(report.summary())


if __name__ == "__main__":
    main()
