"""A join on Tasks must exclude the deleted assignment rows.

Every count here is meant to exclude deleted rows, the schema says so, and the
criteria line under every number claims it. The permission scope carries the condition
for TaskGroups and for nothing else, so a query that joins Tasks without its own
condition breaks the claim silently.

Found by asking for a breakdown by state. It reported 81 tasks in "Ended", a state the
schema description calls unused. Both are true: no undeleted task is in it, and 12,142
deleted ones are. The number was wrong, the sentence beside it said the opposite, and
the state it named is one the documentation calls impossible.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.sql.deleted_rows import exclude_deleted_task_rows, make_null_safe

BREAKDOWN = (
    "SELECT s.Title, COUNT(DISTINCT g.Id) FROM TaskGroups g "
    "JOIN Tasks t ON t.TaskGroupId = g.Id "
    "JOIN TaskStates s ON s.Id = t.TaskStateId "
    "WHERE (g.IsDeleted = 0 OR g.IsDeleted IS NULL) GROUP BY s.Title"
)


@pytest.fixture
def database(tmp_path):
    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, IsDeleted INTEGER);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, TaskStateId INTEGER, IsDeleted INTEGER);"
        "CREATE TABLE TaskStates (Id INTEGER, Title TEXT);"
        "INSERT INTO TaskStates VALUES (1, 'New'), (4, 'Ended');"
        "INSERT INTO TaskGroups VALUES (1, 0), (2, 0);"
        # one live assignment, and one in a state that only ever appears on deleted rows
        "INSERT INTO Tasks VALUES (1, 1, 0), (2, 4, 1);"
    )
    return connection


def test_a_state_that_only_exists_on_deleted_rows_disappears(database):
    before = dict(database.execute(BREAKDOWN).fetchall())
    rewritten, note = exclude_deleted_task_rows(BREAKDOWN)
    after = dict(database.execute(rewritten).fetchall())

    assert before.get("Ended") == 1, "the unfiltered query counts the deleted assignment"
    assert "Ended" not in after
    assert after.get("New") == 1, "the live assignment survives"
    assert note is not None


def test_a_query_that_already_filters_is_left_alone():
    sql = BREAKDOWN.replace("WHERE", "WHERE (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND")
    assert exclude_deleted_task_rows(sql) == (sql, None)


def test_a_query_that_never_joins_tasks_is_left_alone():
    sql = "SELECT COUNT(*) FROM TaskGroups g WHERE g.IsDeleted = 0"
    assert exclude_deleted_task_rows(sql) == (sql, None)


def test_running_it_twice_changes_nothing_the_second_time():
    once, _ = exclude_deleted_task_rows(BREAKDOWN)
    twice, note = exclude_deleted_task_rows(once)
    assert twice == once
    assert note is None


# `IsDeleted = 0` written without the null, which is most of the table.
#
# Two thirds of task groups and half of the assignment rows hold null in that column
# rather than zero, so the comparison is null for them, which is not true, and they are
# dropped. Asked "tasks assigned to me?" the model wrote it that way and answered 1,854
# where the same question phrased as a sentence answers 7,963. Both queries carried a
# deleted-row condition and a criteria line saying deleted rows were excluded, and only
# one of them counted the right rows.


class TestANullUnsafeDeletedTestCase:
    def test_an_equality_test_gains_the_null(self):
        out, note = make_null_safe("WHERE Tasks.IsDeleted = 0 AND TaskGroups.IsDeleted = 0")

        assert "(Tasks.IsDeleted = 0 OR Tasks.IsDeleted IS NULL)" in out
        assert "(TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)" in out
        assert note is not None

    def test_a_condition_already_guarded_is_not_wrapped_twice(self):
        sql = "WHERE (t.IsDeleted = 0 OR t.IsDeleted IS NULL)"

        out, note = make_null_safe(sql)

        assert out == sql
        assert note is None

    def test_only_the_unguarded_half_of_a_mixed_query_changes(self):
        out, _ = make_null_safe(
            "WHERE (g.IsDeleted = 0 OR g.IsDeleted IS NULL) AND t.IsDeleted = 0"
        )

        assert out.count("IS NULL") == 2
        assert "(t.IsDeleted = 0 OR t.IsDeleted IS NULL)" in out

    def test_an_unqualified_column_is_handled(self):
        out, _ = make_null_safe("WHERE IsDeleted = 0")

        assert out == "WHERE (IsDeleted = 0 OR IsDeleted IS NULL)"

    def test_a_query_with_no_deleted_test_is_untouched(self):
        sql = "WHERE AssigneeId = :permitted_user_id"

        out, note = make_null_safe(sql)

        assert out == sql
        assert note is None

    def test_it_runs_before_the_condition_is_added(self):
        # Adding a condition and repairing one that is already there are the same
        # concern, and the repair has to come first or the added one is inspected
        # rather than the model's.
        from src.sql import counting

        names = [c.name for c in counting._CORRECTIONS]

        assert names.index("deleted rows written unsafely") < names.index("deleted rows")
