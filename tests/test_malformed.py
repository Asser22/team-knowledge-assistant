"""Repairing shapes of broken SQL the model produces often enough to name.

Asked "عندي كام تاسك إجمالاً؟", how many tasks do I have in total, the model wrote a
condition hanging off the FROM clause with no WHERE anywhere in the statement. The
permission scope was wrapped around something that does not parse, the whole thing
failed with "near AND: syntax error", and the question fell through to searching prose
and came back with no number, twice in a row.

Left alone it fails safely. It is repaired anyway because the failure is invisible
from outside, the intent is not in doubt, and the alternative is a question that
reliably has no answer.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.sql.malformed import repair

BROKEN = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
    "AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
)


def test_the_missing_where_is_put_back():
    rewritten, note = repair(BROKEN)
    assert " WHERE (TaskGroups.IsDeleted" in rewritten
    assert note is not None


def test_an_alias_survives_the_repair():
    rewritten, _ = repair("SELECT COUNT(*) FROM TaskGroups g AND g.IsDeleted = 0")
    assert rewritten == "SELECT COUNT(*) FROM TaskGroups g WHERE g.IsDeleted = 0"


@pytest.mark.parametrize(
    "sql",
    [
        # a real WHERE, with an AND doing its ordinary job
        "SELECT COUNT(*) FROM TaskGroups WHERE IsDeleted = 0 AND Id > 5",
        "SELECT COUNT(*) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        "WHERE g.IsDeleted = 0",
        # nothing wrong with these at all
        "SELECT COUNT(*) FROM TaskGroups",
        "SELECT COUNT(*) FROM TaskGroups g GROUP BY g.Id",
        "SELECT COUNT(*) FROM TaskGroups g ORDER BY g.Id LIMIT 5",
    ],
)
def test_a_statement_that_parses_is_never_touched(sql):
    assert repair(sql) == (sql, None)


def test_the_repaired_statement_runs(tmp_path):
    """The failure was a syntax error, so the test has to be one SQLite performs."""
    connection = sqlite3.connect(tmp_path / "repair.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, IsDeleted INTEGER);"
        "INSERT INTO TaskGroups VALUES (1, 0), (2, 1);"
    )
    with pytest.raises(sqlite3.OperationalError):
        connection.execute(BROKEN)

    repaired, _ = repair(BROKEN)
    assert connection.execute(repaired).fetchone()[0] == 1
    connection.close()
