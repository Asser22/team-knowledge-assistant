"""Query the database directly, and check any answer the chatbot gives.

    python -m scripts.db schema                      # tables, columns, row counts
    python -m scripts.db states                      # which states are actually used
    python -m scripts.db user <id>                   # one person's totals
    python -m scripts.db sql "SELECT ..."            # run any read-only query
    python -m scripts.db sql --file q.sql            # or from a file
    python -m scripts.db check "how many have I completed" --user <id>

The last one is the reason this exists. It prints the query the model wrote, the
query that actually ran after the permission scope was added, the result, and a
plain-language description of what was counted. Anyone can copy the second query
into `sql` above, change nothing, and get the same number back. A count that
cannot be reproduced by hand should not be believed, including ours.

Read-only throughout. Statements other than SELECT are refused here as well as in
the pipeline, so this is safe to hand to somebody who wants to explore.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, text

from scripts import identities
from src.sql import counting, safety

DEFAULT_DB = "sqlite:///data/taskedin.db"


def _print_table(columns: list[str], rows: list[tuple], limit: int = 50) -> None:
    """Print rows as an aligned table, truncating wide cells rather than wrapping."""
    if not rows:
        print("(no rows)")
        return
    shown = rows[:limit]
    cells = [[_cell(v) for v in row] for row in shown]
    widths = [min(40, max(len(c), *(len(r[i]) for r in cells))) for i, c in enumerate(columns)]
    line = "  ".join(c[:w].ljust(w) for c, w in zip(columns, widths, strict=True))
    print(line)
    print("  ".join("-" * w for w in widths))
    for row in cells:
        print("  ".join(v[:w].ljust(w) for v, w in zip(row, widths, strict=True)))
    if len(rows) > limit:
        print(f"... {len(rows) - limit} more rows")


def _cell(value: object) -> str:
    if value is None:
        return "NULL"
    return str(value).replace("\n", " ")


def _run(engine, sql: str, params: dict | None = None) -> tuple[list[str], list[tuple]]:
    with engine.connect() as connection:
        cursor = connection.execute(text(sql), params or {})
        return list(cursor.keys()), cursor.fetchall()


def cmd_schema(engine, _args) -> None:
    _, tables = _run(
        engine,
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name",
    )
    for (table,) in tables:
        count = _run(engine, f"SELECT COUNT(*) FROM {table}")[1][0][0]
        print(f"\n{table}  ({count:,} rows)")
        for row in _run(engine, f"PRAGMA table_info({table})")[1]:
            print(f"    {row[1]:<24} {row[2]}")


def cmd_states(engine, _args) -> None:
    """Every defined state and how many undeleted tasks are in it.

    Two of the eight have never been used. That is worth seeing directly, because a
    query filtering on one of them returns a zero that looks like a real answer.
    """
    columns, rows = _run(
        engine,
        "SELECT s.Id, s.Title, COUNT(t.Id) AS Tasks "
        "FROM TaskStates s LEFT JOIN Tasks t "
        "  ON t.TaskStateId = s.Id AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
        "GROUP BY s.Id, s.Title ORDER BY Tasks DESC",
    )
    _print_table(columns, rows)


def cmd_user(engine, args) -> None:
    """The totals behind the counting answers, each one a query you can rerun."""
    user = args.user_id
    queries = {
        "task groups created": (
            "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = :u "
            "AND (IsDeleted = 0 OR IsDeleted IS NULL)"
        ),
        "task groups assigned": (
            "SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
            "WHERE t.AssigneeId = :u AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
            "AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)"
        ),
        "visible (created or assigned)": (
            "SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g WHERE (g.IsDeleted = 0 OR "
            "g.IsDeleted IS NULL) AND (g.TaskGroupCreatorId = :u OR g.Id IN "
            "(SELECT TaskGroupId FROM Tasks WHERE AssigneeId = :u "
            "AND (IsDeleted = 0 OR IsDeleted IS NULL)))"
        ),
        "assigned and completed": (
            "SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
            "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :u "
            "AND s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
            "AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)"
        ),
    }
    print(f"user {user}\n")
    for label, sql in queries.items():
        value = _run(engine, sql, {"u": user})[1][0][0]
        print(f"  {label:<32} {value:>10,}")
    print("\n  assigned and completed must never exceed task groups assigned.")


def cmd_sql(engine, args) -> None:
    sql = Path(args.file).read_text() if args.file else args.statement
    try:
        safety.check_query(sql)
    except safety.UnsafeQueryError as exc:
        print(f"refused: {exc}")
        raise SystemExit(1) from exc
    columns, rows = _run(engine, sql)
    _print_table(columns, rows, limit=args.limit)
    print(f"\n{len(rows):,} row(s)")


def cmd_check(engine, args) -> None:
    """Show every step between a question and its number, so it can be verified."""
    result = counting.answer_counting_question(engine, args.question, args.user, today=date.today())
    print(f"question   {args.question}")
    print(f"asked as   {args.user}\n")
    print("the model wrote:")
    print(f"  {result.sql_generated}\n")
    for note in result.notes:
        print(f"note       {note}\n")
    if result.rejected_reason:
        print(f"refused    {result.rejected_reason}")
        return
    print("what actually ran, after the permission scope was added:")
    print(f"  {result.sql_executed}\n")
    print(f"result     {result.rows}")
    print(f"counted    {result.criteria}")
    print("\nCopy the second query into `python -m scripts.db sql` to reproduce it,")
    print(f"replacing :permitted_user_id with {args.user}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("schema").set_defaults(func=cmd_schema)
    sub.add_parser("states").set_defaults(func=cmd_states)

    user = sub.add_parser("user")
    user.add_argument("user_id")
    user.set_defaults(func=cmd_user)

    sql = sub.add_parser("sql")
    sql.add_argument("statement", nargs="?")
    sql.add_argument("--file")
    sql.add_argument("--limit", type=int, default=50)
    sql.set_defaults(func=cmd_sql)

    check = sub.add_parser("check")
    check.add_argument("question")
    check.add_argument(
        "--user",
        help="Ask as this employee. Defaults to the busiest identity in the database",
    )
    check.set_defaults(func=cmd_check)

    args = parser.parse_args()
    if args.command == "sql" and not args.statement and not args.file:
        parser.error("give a statement or --file")
    engine = create_engine(args.db)
    if args.command == "check" and not args.user:
        args.user = identities.default_identity(engine)
    args.func(engine, args)


if __name__ == "__main__":
    main()
