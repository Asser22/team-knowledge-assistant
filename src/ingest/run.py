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
) -> IngestionReport:
    started = time.monotonic()
    report = IngestionReport()

    client = collection.get_client()
    name = collection.create_collection(client, collection_name, recreate=full_rebuild)

    tasks = source.tasks(since=since, limit=limit)
    report.tasks_read = len(tasks)
    if not tasks:
        report.seconds = time.monotonic() - started
        return report

    task_ids = [t.task_id for t in tasks]
    chat_provider = chat_source or source
    chat_by_task = chat_provider.chat_for_tasks(task_ids)

    all_pieces = []
    for task in tasks:
        all_pieces.extend(pipeline.build_pieces_for_task(task, chat_by_task.get(task.task_id, [])))

    report.pieces_built = len(all_pieces)
    report.pieces_indexed = indexer.index_pieces(client, all_pieces, name)
    report.seconds = time.monotonic() - started

    if record_state:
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
    parser.add_argument("--limit", type=int, help="Maximum number of tasks to process")
    parser.add_argument(
        "--full-rebuild",
        action="store_true",
        help="Delete and recreate the collection before loading",
    )
    parser.add_argument("--collection", help="Override the collection name")
    args = parser.parse_args()

    if not args.tasks_file:
        parser.error(
            "--tasks-file is required until the task database connection is configured; "
            "see src/ingest/extract.py for the database and Firebase sources"
        )

    source = extract.FileSource(
        args.tasks_file,
        args.chat_file,
        field_map=_load_field_map(args.field_map),
        chat_field_map=_load_field_map(args.chat_field_map),
    )
    since = datetime.fromisoformat(args.since) if args.since else None

    report = run_ingestion(
        source,
        since=since,
        limit=args.limit,
        full_rebuild=args.full_rebuild,
        collection_name=args.collection,
    )
    print(report.summary())


if __name__ == "__main__":
    main()
