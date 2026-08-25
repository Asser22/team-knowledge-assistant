"""Widening an inner join on Tasks that the question did not need.

An inner join drops every task group with no undeleted assignment row, 180 of them
here. On one real question that is the difference between 714 and 701, and 701 is
close enough to be believed.
"""

from __future__ import annotations

from src.sql.unnecessary_join import widen_unnecessary_join

# The query the model wrote for "كام تاسك ليا بدأت في 2019؟". It joins Tasks and then
# asks nothing of it, which is how 13 task groups disappeared.
DATE_ONLY = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
    "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
    "WHERE TaskGroups.StartDate >= '2019-01-01' AND TaskGroups.StartDate < '2020-01-01' "
    "AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
    "AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
)


def test_a_join_the_question_did_not_need_becomes_a_left_join():
    rewritten, note = widen_unnecessary_join(DATE_ONLY)
    assert "LEFT JOIN Tasks" in rewritten
    assert note is not None
    assert "left join" in note


def test_a_query_about_assignment_is_left_alone():
    sql = DATE_ONLY.replace("WHERE", "WHERE t.AssigneeId = :permitted_user_id AND")
    rewritten, note = widen_unnecessary_join(sql)
    assert rewritten == sql
    assert note is None


def test_a_query_about_state_is_left_alone():
    sql = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed'"
    )
    rewritten, note = widen_unnecessary_join(sql)
    assert rewritten == sql
    assert note is None


def test_a_query_that_never_joins_tasks_is_left_alone():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"
    assert widen_unnecessary_join(sql) == (sql, None)


def test_running_it_twice_changes_nothing_the_second_time():
    once, _ = widen_unnecessary_join(DATE_ONLY)
    twice, note = widen_unnecessary_join(once)
    assert twice == once
    assert note is None


def test_a_bare_deleted_test_is_widened_so_the_left_join_still_helps():
    """`t.IsDeleted = 0` is false for the null row, undoing the whole rewrite."""
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "WHERE TaskGroups.StartDate >= '2019-01-01' AND t.IsDeleted = 0"
    )
    rewritten, _ = widen_unnecessary_join(sql)
    assert "LEFT JOIN Tasks" in rewritten
    assert "(t.IsDeleted = 0 OR t.IsDeleted IS NULL)" in rewritten


def test_the_rewrite_is_still_valid_sql_and_returns_the_wider_count(tmp_path):
    """The point of the change, checked end to end on a database, not by shape."""
    import sqlite3

    path = tmp_path / "t.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, StartDate TEXT, IsDeleted INTEGER);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, IsDeleted INTEGER);"
        # two task groups in range; only one has an assignment row
        "INSERT INTO TaskGroups VALUES (1, '2019-05-01', 0), (2, '2019-06-01', 0);"
        "INSERT INTO Tasks VALUES (1, 0);"
    )
    before = connection.execute(DATE_ONLY).fetchone()[0]
    after = connection.execute(widen_unnecessary_join(DATE_ONLY)[0]).fetchone()[0]
    connection.close()

    assert before == 1, "the inner join drops the unassigned task group"
    assert after == 2, "the left join keeps it"


def test_a_group_whose_assignment_rows_are_all_deleted_is_kept(tmp_path):
    """The case that made the question return 701 instead of 714.

    A left join alone does not fix this. The group has assignment rows, so it joins
    to them and gets IsDeleted = 1 rather than a null row, and a deleted-row test in
    the WHERE discards it exactly as the inner join did. The test has to move into the
    join condition. All 13 of the missing task groups are of this kind: not one of
    them lacks a Tasks row.
    """
    import sqlite3

    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, StartDate TEXT, IsDeleted INTEGER);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, IsDeleted INTEGER);"
        "INSERT INTO TaskGroups VALUES (1, '2019-05-01', 0), (2, '2019-06-01', 0),"
        " (3, '2019-07-01', 0);"
        # group 1 assigned; group 2 assigned but the row is deleted; group 3 never assigned
        "INSERT INTO Tasks VALUES (1, 0), (2, 1);"
    )
    before = connection.execute(DATE_ONLY).fetchone()[0]
    after = connection.execute(widen_unnecessary_join(DATE_ONLY)[0]).fetchone()[0]
    connection.close()

    assert before == 1, "the inner join keeps only the group with a live assignment"
    assert after == 3, "all three task groups exist and all three must be counted"
