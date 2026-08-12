"""Records when ingestion last ran.

Kept in a small file rather than derived from the index. Qdrant can return a
point's ingested_at, but not the maximum across the collection without an
aggregation, and reading one arbitrary point would report a time that is not the
last run. The health endpoint states a fact, so it needs the real value.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from src.config import PROJECT_ROOT
from src.models import utc_now

STATE_PATH = PROJECT_ROOT / "data" / "ingestion-state.json"


def record_run(
    pieces_indexed: int,
    tasks_read: int,
    seconds: float,
    path: Path | None = None,
) -> None:
    state_path = path or STATE_PATH
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "finished_at": utc_now().isoformat(),
                "pieces_indexed": pieces_indexed,
                "tasks_read": tasks_read,
                "seconds": round(seconds, 1),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def last_run(path: Path | None = None) -> dict | None:
    state_path = path or STATE_PATH
    if not state_path.exists():
        return None
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def last_run_finished_at(path: Path | None = None) -> datetime | None:
    state = last_run(path)
    if not state or not state.get("finished_at"):
        return None
    try:
        return datetime.fromisoformat(state["finished_at"])
    except ValueError:
        return None
