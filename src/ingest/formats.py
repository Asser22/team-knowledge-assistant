"""Reading whatever format the sample data actually arrives in.

The design document says the real sources are a SQL task database and Firebase, but
a sample handed over under an NDA is usually an export, and which export format is
not known until it arrives. Rather than assume JSON and fail at the first step, this
detects the format and returns the same list of dictionaries either way.

Handled: JSON (a list, or an object wrapping one, or a Firebase style map keyed by
id), JSON Lines, CSV, TSV, and Excel. A SQL dump cannot be read generically and is
reported with the command to load it into a database instead.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

Record = dict[str, Any]

JSON_SUFFIXES = {".json"}
JSONL_SUFFIXES = {".jsonl", ".ndjson"}
CSV_SUFFIXES = {".csv"}
TSV_SUFFIXES = {".tsv", ".tab"}
EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xls"}
SQL_SUFFIXES = {".sql", ".dump"}


class UnsupportedFormat(ValueError):
    """Raised when a file cannot be read as records, with what to do instead."""


def load_records(path: str | Path, sheet: str | int = 0) -> list[Record]:
    """Read a data file into a list of records, whatever its format."""
    path = Path(path)
    if not path.exists():
        raise UnsupportedFormat(f"no such file: {path}")

    suffix = path.suffix.lower()

    if suffix in JSON_SUFFIXES:
        return _from_json(path)
    if suffix in JSONL_SUFFIXES:
        return _from_jsonl(path)
    if suffix in CSV_SUFFIXES:
        return _from_delimited(path, delimiter=",")
    if suffix in TSV_SUFFIXES:
        return _from_delimited(path, delimiter="\t")
    if suffix in EXCEL_SUFFIXES:
        return _from_excel(path, sheet)
    if suffix in SQL_SUFFIXES:
        raise UnsupportedFormat(
            f"{path.name} is a database dump, which cannot be read as records directly.\n"
            "Load it into a database first, then point the pipeline at that:\n"
            f"  psql -d taskedin -f {path}          # PostgreSQL\n"
            f"  sqlite3 taskedin.db < {path}        # SQLite\n"
            "then set TASKEDIN_DB_URL and use the database source in "
            "src/ingest/extract.py."
        )

    # No recognised extension. Exports are often named without one, so the contents
    # are worth a look before giving up.
    detected = _sniff(path)
    if detected:
        return detected

    raise UnsupportedFormat(
        f"cannot tell what format {path.name} is. Supported: "
        f"{', '.join(sorted(JSON_SUFFIXES | JSONL_SUFFIXES | CSV_SUFFIXES | TSV_SUFFIXES | EXCEL_SUFFIXES))}. "
        "If it is something else, convert it to JSON or CSV first."
    )


def _from_json(path: Path) -> list[Record]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return _normalise_json(raw, path.name)


def _normalise_json(raw: Any, name: str) -> list[Record]:
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict)]

    if isinstance(raw, dict):
        # An object wrapping the list, such as {"tasks": [...]}.
        for value in raw.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value

        # A Firebase style map keyed by identifier. The key is often the only place
        # the record's own id appears, so it is preserved rather than discarded.
        records = []
        for key, value in raw.items():
            if isinstance(value, dict):
                records.append({"_key": key, **value})
        if records:
            return records

    raise UnsupportedFormat(
        f"{name} is JSON but not a list of records, and no list was found inside it. "
        "Check what the top level actually contains."
    )


def _from_jsonl(path: Path) -> list[Record]:
    records = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise UnsupportedFormat(f"{path.name} line {number} is not valid JSON: {exc}") from exc
        if isinstance(value, dict):
            records.append(value)
    return records


def _from_delimited(path: Path, delimiter: str) -> list[Record]:
    # utf-8-sig strips the byte order mark Excel adds when it saves CSV, which
    # otherwise becomes part of the first column's name.
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        return [{k: v for k, v in row.items() if k is not None} for row in reader]


def _from_excel(path: Path, sheet: str | int) -> list[Record]:
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover
        raise UnsupportedFormat("reading Excel needs pandas and openpyxl installed") from exc

    frame = pd.read_excel(path, sheet_name=sheet, dtype=object)
    # NaN is not JSON serialisable and means "empty" here, so it becomes None.
    return [
        {k: (None if _is_missing(v) else v) for k, v in row.items()}
        for row in frame.to_dict(orient="records")
    ]


def _is_missing(value: Any) -> bool:
    try:
        import pandas as pd

        return bool(pd.isna(value))
    except (ImportError, ValueError, TypeError):
        return value is None


def _sniff(path: Path) -> list[Record] | None:
    """Guess from the contents when the filename gives nothing away."""
    try:
        head = path.read_text(encoding="utf-8-sig")[:8192].lstrip()
    except UnicodeDecodeError:
        return None

    if not head:
        return None

    if head[0] in "[{":
        try:
            return _normalise_json(json.loads(path.read_text(encoding="utf-8")), path.name)
        except (json.JSONDecodeError, UnsupportedFormat):
            # A JSON Lines file also starts with a brace, and fails to parse whole.
            try:
                return _from_jsonl(path)
            except UnsupportedFormat:
                return None

    first_line = head.splitlines()[0] if head.splitlines() else ""
    if first_line.count("\t") >= 1:
        return _from_delimited(path, delimiter="\t")
    if first_line.count(",") >= 1:
        return _from_delimited(path, delimiter=",")

    return None


def describe_source(path: str | Path) -> str:
    """A one line description of what was read, for the exploration summary."""
    path = Path(path)
    records = load_records(path)
    fields = len({key for record in records for key in record})
    return f"{path.name}: {len(records)} records, {fields} distinct fields"
