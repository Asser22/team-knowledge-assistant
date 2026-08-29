"""A row whose end precedes its start has no duration.

Asked which of their tasks took the shortest time, the system answered with a task
lasting minus 346 days. Twelve task groups out of 172,062 are recorded that way, and
sorted by duration they come first every time, so every question about the shortest
task was answered by one of them.
"""

from __future__ import annotations

from src.sql import counting
from src.sql.durations import require_a_real_duration

SHORTEST = (
    "SELECT Id, julianday(EndDate) - julianday(StartDate) AS Duration "
    "FROM TaskGroups WHERE Id > 1 ORDER BY Duration ASC LIMIT 1"
)


def test_a_duration_query_leaves_out_rows_that_cannot_have_one():
    rewritten, note = require_a_real_duration(SHORTEST)
    assert note is not None
    assert "TaskGroups.EndDate >= TaskGroups.StartDate" in rewritten


def test_a_query_with_no_where_keeps_its_ordering_after_the_new_clause():
    sql = "SELECT julianday(EndDate) - julianday(StartDate) AS d FROM TaskGroups ORDER BY d LIMIT 1"
    rewritten, _ = require_a_real_duration(sql)
    assert rewritten.index("WHERE") < rewritten.index("ORDER BY")
    assert rewritten.endswith("LIMIT 1")


def test_a_query_that_does_not_measure_a_duration_is_untouched():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE Id > 1"
    assert require_a_real_duration(sql) == (sql, None)


def test_a_query_that_already_guards_itself_is_untouched():
    sql = "SELECT julianday(EndDate) - julianday(StartDate) FROM TaskGroups WHERE EndDate >= StartDate"
    assert require_a_real_duration(sql) == (sql, None)


def test_the_rewritten_query_parses():
    import sqlite3

    rewritten, _ = require_a_real_duration(SHORTEST)
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE TaskGroups (Id INTEGER, StartDate TEXT, EndDate TEXT)")
    connection.execute(f"EXPLAIN {rewritten}")


def test_it_is_in_the_chain():
    assert "duration needs both dates in order" in [c.name for c in counting._CORRECTIONS]
