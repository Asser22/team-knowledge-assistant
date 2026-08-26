"""Closing the gaps a removed predicate leaves behind.

Every case here is checked by running the result against SQLite rather than by
comparing strings. A repaired query that merely looks plausible is worth nothing: the
failure that prompted this file produced `... AND` with nothing after it, which reads
fine until the database rejects it, and the rejection surfaced as one phrasing of a
question refusing while four others answered.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.sql import date_filter, prune

DATES = "AND (T.StartDate >= '2026-01-01' AND T.StartDate < '2027-01-01')"


@pytest.fixture
def database(tmp_path):
    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE T (Id INTEGER, StartDate TEXT, State TEXT, IsDeleted INTEGER);"
        "INSERT INTO T VALUES (1, '2019-01-01', 'Completed', 0),"
        " (2, '2020-01-01', 'New', 0), (3, '2021-01-01', 'Completed', 1);"
    )
    return connection


# Each case is the query the model wrote. All of them name no period, so every date
# comparison must come out, and what is left must still run.
SHAPES = [
    # the shape that broke: both dates sharing one bracket
    f"SELECT COUNT(*) FROM T WHERE T.State = 'Completed' {DATES} AND T.IsDeleted = 0",
    # the bracket first, real conditions after
    f"SELECT COUNT(*) FROM T WHERE T.IsDeleted = 0 {DATES}",
    # dates as the only condition, in a bracket
    f"SELECT COUNT(*) FROM T WHERE T.IsDeleted = 0 AND ({DATES[4:]})",
    # dates unbracketed, in the middle
    "SELECT COUNT(*) FROM T WHERE T.State = 'Completed' AND T.StartDate >= '2026-01-01' "
    "AND T.StartDate < '2027-01-01' AND T.IsDeleted = 0",
    # dates unbracketed, at the end
    "SELECT COUNT(*) FROM T WHERE T.IsDeleted = 0 AND T.StartDate >= '2026-01-01'",
    # dates unbracketed, at the start
    "SELECT COUNT(*) FROM T WHERE T.StartDate >= '2026-01-01' AND T.IsDeleted = 0",
    # the only condition there is, so the WHERE itself has to go
    "SELECT COUNT(*) FROM T WHERE T.StartDate >= '2026-01-01'",
    # the only condition, with a clause after it that the empty WHERE would break
    "SELECT COUNT(*) FROM T WHERE T.StartDate >= '2026-01-01' ORDER BY T.Id LIMIT 5",
    # nested one level deeper
    f"SELECT COUNT(*) FROM T WHERE (T.State = 'Completed' {DATES}) AND T.IsDeleted = 0",
    # three date bounds together
    "SELECT COUNT(*) FROM T WHERE T.StartDate >= '2026-01-01' AND T.StartDate "
    "< '2027-01-01' AND T.StartDate <> '2026-06-01' AND T.IsDeleted = 0",
]


@pytest.mark.parametrize("sql", SHAPES)
def test_the_repaired_query_still_runs(sql, database):
    rewritten, note = date_filter.drop_unrequested_date_filter(sql, "how many have I completed")
    assert note is not None, "the date range should have been removed"
    assert "2026-01-01" not in rewritten
    database.execute(rewritten).fetchall()


@pytest.mark.parametrize("sql", SHAPES)
def test_the_conditions_the_question_asked_for_survive(sql, database):
    rewritten, _ = date_filter.drop_unrequested_date_filter(sql, "how many have I completed")
    if "State = 'Completed'" in sql:
        assert "State = 'Completed'" in rewritten
    if "IsDeleted = 0" in sql:
        assert "IsDeleted = 0" in rewritten
    if "ORDER BY" in sql:
        assert "ORDER BY T.Id" in rewritten
        assert "LIMIT 5" in rewritten


def test_removing_the_only_condition_widens_the_result(database):
    """Not merely valid: the whole point is that more rows come back."""
    sql = "SELECT COUNT(*) FROM T WHERE T.StartDate >= '2026-01-01'"
    before = database.execute(sql).fetchone()[0]
    rewritten, _ = date_filter.drop_unrequested_date_filter(sql, "how many tasks")
    after = database.execute(rewritten).fetchone()[0]
    assert before == 0
    assert after == 3


def test_repair_leaves_a_query_with_no_holes_alone():
    sql = "SELECT COUNT(*) FROM T WHERE T.IsDeleted = 0"
    assert prune.repair(sql) == sql


def test_repair_collapses_nesting_of_any_depth():
    holes = f"(({prune.PLACEHOLDER} AND {prune.PLACEHOLDER}) AND {prune.PLACEHOLDER})"
    assert prune.repair(f"SELECT 1 FROM T WHERE {holes} AND T.IsDeleted = 0") == (
        "SELECT 1 FROM T WHERE T.IsDeleted = 0"
    )
