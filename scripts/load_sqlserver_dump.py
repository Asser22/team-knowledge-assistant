"""Load a SQL Server dump into SQLite so the rest of the tooling can use it.

    python -m scripts.load_sqlserver_dump --dump data/scriptAI.sql --out data/taskedin.db

The sample data arrived as a SQL Server script: `USE [db]`, `GO` batch separators,
`[dbo].[Table]` names, `N'...'` unicode literals and `CAST(N'...' AS DateTime2)`
timestamps, encoded UTF-16. None of that can be read as records directly, and the
design document's counting path needs a real database anyway, so this converts once
and everything downstream works against SQLite.

Deliberately not a general SQL Server parser. It reads `CREATE TABLE` for column
names and types, and `INSERT ... VALUES (...)` for rows, which is all this dump
contains. Anything it does not understand it reports rather than skips quietly.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CREATE_TABLE = re.compile(r"^CREATE TABLE \[dbo\]\.\[(\w+)\]\(", re.MULTILINE)
COLUMN = re.compile(r"^\s*\[(\w+)\]\s+\[?(\w+)\]?", re.MULTILINE)
INSERT_HEAD = re.compile(r"^INSERT \[dbo\]\.\[(\w+)\] \(([^)]*)\) VALUES ")

# SQL Server types mapped to what SQLite should store them as. SQLite is dynamically
# typed, so this is documentation as much as declaration, but it keeps integers
# integer so counting queries behave.
TYPE_MAP = {
    "int": "INTEGER",
    "bigint": "INTEGER",
    "smallint": "INTEGER",
    "tinyint": "INTEGER",
    "bit": "INTEGER",
    "float": "REAL",
    "real": "REAL",
    "decimal": "REAL",
    "numeric": "REAL",
    "money": "REAL",
}


def read_text(path: Path) -> str:
    """Read the dump, whatever it is encoded as.

    The sample arrived UTF-16 little-endian with a byte order mark, which every
    ordinary text tool reads as binary noise.
    """
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("utf-16-le", errors="replace")


def parse_schema(text: str) -> dict[str, list[tuple[str, str]]]:
    """Table name to its list of (column, sqlite type)."""
    tables: dict[str, list[tuple[str, str]]] = {}

    for match in CREATE_TABLE.finditer(text):
        name = match.group(1)
        body_start = match.end()
        body_end = text.find("CONSTRAINT", body_start)
        if body_end == -1:
            body_end = text.find(") ON [PRIMARY]", body_start)
        body = text[body_start:body_end]

        columns = []
        for column in COLUMN.finditer(body):
            column_name, sql_type = column.group(1), column.group(2).lower()
            columns.append((column_name, TYPE_MAP.get(sql_type, "TEXT")))
        if columns:
            tables[name] = columns

    return tables


def split_values(values: str) -> list[str]:
    """Split one VALUES tuple on commas that are not inside a string literal.

    T-SQL escapes a quote by doubling it, so a naive split on commas corrupts any
    text containing one, which Arabic free text does constantly.
    """
    parts: list[str] = []
    current: list[str] = []
    in_string = False
    depth = 0
    index = 0

    while index < len(values):
        char = values[index]

        if in_string:
            if char == "'":
                if index + 1 < len(values) and values[index + 1] == "'":
                    current.append("''")
                    index += 2
                    continue
                in_string = False
            current.append(char)
        elif char == "'":
            in_string = True
            current.append(char)
        elif char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1

    if current:
        parts.append("".join(current).strip())
    return parts


def statement_is_complete(buffer: str) -> bool:
    """True when the buffer holds a whole INSERT rather than part of one.

    Task titles and descriptions are free text and contain line breaks, so a single
    INSERT can span many lines. Reading line by line drops every one of them: in this
    dump that was 68,384 of 172,062 task groups, silently, on the table that holds
    all the content. Completeness is decided by tracking whether the scan ends inside
    a string literal, with '' as the escape T-SQL uses.
    """
    in_string = False
    depth = 0
    index = 0

    while index < len(buffer):
        char = buffer[index]
        if in_string:
            if char == "'":
                if index + 1 < len(buffer) and buffer[index + 1] == "'":
                    index += 2
                    continue
                in_string = False
        elif char == "'":
            in_string = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        index += 1

    return not in_string and depth == 0


CAST_VALUE = re.compile(r"^CAST\(\s*(.*?)\s+AS\s+\w+.*\)$", re.DOTALL | re.IGNORECASE)


def parse_value(token: str) -> object:
    """One SQL literal to a Python value."""
    token = token.strip()

    if not token or token.upper() == "NULL":
        return None

    cast = CAST_VALUE.match(token)
    if cast:
        return parse_value(cast.group(1))

    if token.startswith(("N'", "n'")):
        token = token[1:]
    if token.startswith("'") and token.endswith("'") and len(token) >= 2:
        return token[1:-1].replace("''", "'")

    try:
        return int(token)
    except ValueError:
        pass
    try:
        return float(token)
    except ValueError:
        pass
    return token


def load(dump: Path, out: Path, progress_every: int = 100_000) -> dict[str, int]:
    text = read_text(dump)
    tables = parse_schema(text)
    if not tables:
        raise SystemExit(f"no CREATE TABLE statements found in {dump}")

    if out.exists():
        out.unlink()
    connection = sqlite3.connect(out)
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")

    for name, columns in tables.items():
        definition = ", ".join(f'"{c}" {t}' for c, t in columns)
        connection.execute(f'CREATE TABLE "{name}" ({definition})')

    counts = dict.fromkeys(tables, 0)
    unparsed = 0
    batch: dict[str, list[tuple]] = {name: [] for name in tables}
    column_cache: dict[str, list[str]] = {}

    lines = text.splitlines()
    position = 0

    while position < len(lines):
        line = lines[position]
        position += 1

        if not line.startswith("INSERT [dbo].["):
            continue

        # Free text containing line breaks means one statement can span many lines.
        statement = line
        while not statement_is_complete(statement) and position < len(lines):
            statement += "\n" + lines[position]
            position += 1
        line = statement

        head = INSERT_HEAD.match(line)
        if not head:
            unparsed += 1
            continue

        table, column_text = head.group(1), head.group(2)
        if table not in tables:
            unparsed += 1
            continue

        key = f"{table}|{column_text}"
        if key not in column_cache:
            column_cache[key] = [c.strip().strip("[]") for c in column_text.split(",")]
        columns = column_cache[key]

        values_text = line[head.end() :].strip()
        if values_text.startswith("("):
            values_text = values_text[1:]
        if values_text.endswith(")"):
            values_text = values_text[:-1]

        values = [parse_value(v) for v in split_values(values_text)]
        if len(values) != len(columns):
            unparsed += 1
            continue

        batch[table].append(tuple(values))
        counts[table] += 1

        if len(batch[table]) >= 5000:
            _flush(connection, table, columns, batch[table])
            batch[table] = []

        total = sum(counts.values())
        if progress_every and total % progress_every == 0:
            print(f"  {total:,} rows", file=sys.stderr)

    for table, rows in batch.items():
        if rows:
            key = next(k for k in column_cache if k.startswith(f"{table}|"))
            _flush(connection, table, column_cache[key], rows)

    connection.commit()
    _add_indexes(connection, tables)
    connection.commit()
    _collect_statistics(connection)
    connection.commit()
    connection.close()

    if unparsed:
        print(f"warning: {unparsed} INSERT lines could not be parsed", file=sys.stderr)
    return counts


def _flush(connection, table: str, columns: list[str], rows: list[tuple]) -> None:
    placeholders = ", ".join("?" * len(columns))
    names = ", ".join(f'"{c}"' for c in columns)
    connection.executemany(f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})', rows)


def _add_indexes(connection, tables: dict) -> None:
    """The columns every later query filters on: the permission fields and the joins."""
    wanted = [
        ("Tasks", "TaskGroupId"),
        ("Tasks", "AssigneeId"),
        ("Tasks", "TaskStateId"),
        ("Tasks", "IsDeleted"),
        ("TaskGroups", "TaskGroupCreatorId"),
        ("TaskGroups", "IsDeleted"),
        ("TaskGroupReporters", "TaskGroupId"),
        ("TaskGroupReporters", "ReporterId"),
        ("TaskHistories", "TaskId"),
    ]
    for table, column in wanted:
        if table in tables and any(c == column for c, _ in tables[table]):
            connection.execute(
                f'CREATE INDEX IF NOT EXISTS "ix_{table}_{column}" ON "{table}" ("{column}")'
            )


def _collect_statistics(connection) -> None:
    """Record how selective each index is, so the planner picks the right one.

    Without this the indexes exist but SQLite has no idea what is in them, and it
    guesses. On the counting queries it guessed badly: it drove the join from the
    state table, which has six useful values across 389,000 rows, instead of from the
    assignee index. One question took 18.5 seconds against a 10 second budget, so the
    count was cancelled, the question quietly fell through to the search path, and the
    answer came back with no number in it at all. The same query takes 0.03 seconds
    once this has run.

    It belongs here rather than in a note somewhere because the timeout is invisible
    from the outside: nothing about a rebuilt database looks wrong until a question is
    asked, and then the failure appears as a bad answer rather than as an error.
    """
    print("  collecting index statistics", file=sys.stderr)
    connection.execute("ANALYZE")


def main() -> int:
    parser = argparse.ArgumentParser(description="Load a SQL Server dump into SQLite")
    parser.add_argument("--dump", required=True, help="The .sql script")
    parser.add_argument("--out", required=True, help="SQLite file to create")
    args = parser.parse_args()

    counts = load(Path(args.dump), Path(args.out))

    print(f"\nloaded into {args.out}")
    for table, count in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {table:<24} {count:>9,} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
