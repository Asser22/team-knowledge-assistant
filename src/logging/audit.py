"""Request logging, Appendix G.

Logs contain company content, so they are stored with the same protection as the
data itself, inside the environment and never in an external logging service.

Retrieved and re-ranked identifiers let us reconstruct exactly what the model saw
for any answer that turns out to be wrong. The executed SQL, recorded after the
permission condition is added, is the evidence that permission scoping was
applied; this is what an audit would examine.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from src.config import PROJECT_ROOT
from src.models import utc_now

LOG_DIR = PROJECT_ROOT / "data" / "logs"


class RequestLog(BaseModel):
    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = Field(default_factory=utc_now)
    user_id: str
    question: str
    detected_language: str | None = None
    route: str | None = None
    rewritten_queries: list[str] = Field(default_factory=list)
    date_filter: dict[str, str | None] = Field(default_factory=dict)
    retrieved_piece_ids: list[str] = Field(default_factory=list)
    reranked_piece_ids: list[str] = Field(default_factory=list)
    sql_generated: str | None = None
    sql_executed: str | None = None  # after the permission condition is added
    sql_rejected_reason: str | None = None
    # What our own code changed about the model's query, and why. Seven corrections
    # can apply, each one widening or narrowing the statement before it runs, and
    # without this the log shows only the query that went in and the one that came
    # out. A silently rewritten query is worse than a wrong one: nobody can tell
    # afterwards which of the two ran, or which rule moved it.
    sql_corrections: list[str] = Field(default_factory=list)
    coverage: str | None = None
    verification_passed: bool = True
    duration_ms: int = 0
    error: str | None = None

    def write(self, log_dir: Path | None = None) -> Path:
        directory = log_dir or LOG_DIR
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"requests-{self.timestamp.date().isoformat()}.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            f.write(self.model_dump_json() + "\n")
        return path


def detect_language(text: str) -> str:
    """Rough script detection, used for per category evaluation and logging."""
    arabic = sum(1 for c in text if "؀" <= c <= "ۿ")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    if arabic and latin:
        # A few stray Latin characters in an Arabic question are common, and the
        # reverse also happens; "mixed" is reserved for a real blend.
        ratio = min(arabic, latin) / max(arabic, latin)
        return "mixed" if ratio > 0.15 else ("ar" if arabic > latin else "en")
    if arabic:
        return "ar"
    return "en"


def read_logs(log_dir: Path | None = None) -> list[dict[str, Any]]:
    directory = log_dir or LOG_DIR
    if not directory.exists():
        return []
    entries: list[dict[str, Any]] = []
    for path in sorted(directory.glob("requests-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                entries.append(json.loads(line))
    return entries
