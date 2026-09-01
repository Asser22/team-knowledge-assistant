"""Every column in a row counting the same thing.

Asked how many tasks are visible, assigned, completed and created, all at once, the
model wrote a query whose first column counts task groups and whose other three count
joined rows. A task group holds many tasks, so the joins multiply each group by how
many it has, and somebody who can see 622 task groups was told they had completed
10,379 of them. Four figures under one heading, one of them right.
"""

from __future__ import annotations

import sqlite3

from src.sql import counting, sanity
from src.sql.fanned_out_counts import count_groups_not_rows
from src.sql.redundant_scope import drop_restated_scope

FANNED = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) AS V, "
    "SUM(CASE WHEN Tasks.AssigneeId = :permitted_user_id THEN 1 ELSE 0 END) AS A, "
    "SUM(CASE WHEN TaskStates.Title = 'Completed' THEN 1 ELSE 0 END) AS C "
    "FROM TaskGroups JOIN Tasks ON TaskGroups.Id = Tasks.TaskGroupId "
    "JOIN TaskStates ON Tasks.TaskStateId = TaskStates.Id"
)


def test_summed_rows_become_counted_groups():
    rewritten, note = count_groups_not_rows(FANNED)
    assert note is not None
    assert rewritten.count("COUNT(DISTINCT CASE WHEN") == 2
    assert "SUM(CASE WHEN" not in rewritten


def test_a_query_that_cannot_fan_out_is_left_alone():
    """Without a join to Tasks there is one row per task group, and a sum over rows is
    a count of groups already."""
    sql = "SELECT SUM(CASE WHEN TaskGroups.IsDeleted = 0 THEN 1 ELSE 0 END) FROM TaskGroups"
    assert count_groups_not_rows(sql) == (sql, None)


def test_the_rewritten_query_parses():
    rewritten, _ = count_groups_not_rows(FANNED)
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE TaskGroups (Id INTEGER)")
    connection.execute(
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER, TaskStateId INTEGER)"
    )
    connection.execute("CREATE TABLE TaskStates (Id INTEGER, Title TEXT)")
    connection.execute(f"EXPLAIN {rewritten.replace(':permitted_user_id', '1')}")


# The same question also made the model invent a column to name the permission
# boundary, which this schema does not have because the boundary is added afterwards.
def test_an_invented_visibility_column_is_removed_not_renamed():
    sql = "SELECT COUNT(*) FROM TaskGroups JOIN Tasks ON a=b\nWHERE\n  TaskGroups.IsVisible = 1;"
    rewritten, note = drop_restated_scope(sql)
    assert note is not None
    assert "IsVisible" not in rewritten
    assert "WHERE;" not in rewritten and not rewritten.rstrip(";").rstrip().endswith("WHERE")


def test_a_real_condition_beside_it_survives():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.IsVisible = 1 AND TaskGroups.IsDeleted = 0"
    rewritten, _ = drop_restated_scope(sql)
    assert "IsDeleted = 0" in rewritten and "IsVisible" not in rewritten


def test_a_query_naming_no_such_column_is_untouched():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"
    assert drop_restated_scope(sql) == (sql, None)


# The check that should have caught the impossible figures and did not, because it read
# one number and the answer had four.
def test_every_figure_in_a_row_is_checked_against_the_scope(tmp_path):
    from sqlalchemy import create_engine

    path = tmp_path / "scope.db"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE TaskGroups (Id INTEGER, TaskGroupCreatorId INTEGER, IsDeleted INTEGER)"
    )
    connection.execute(
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER, IsDeleted INTEGER)"
    )
    for group in range(1, 11):
        connection.execute("INSERT INTO TaskGroups VALUES (?, 901, 0)", (group,))
    connection.commit()

    engine = create_engine(f"sqlite:///{path}")
    impossible = [{"Visible": 10, "Completed": 400, "Created": 12}]
    note = sanity.every_figure_checked(engine, "901", impossible)
    assert note is not None and "400" in note and "12" in note

    assert sanity.every_figure_checked(engine, "901", [{"Visible": 10, "Done": 4}]) is None


def test_both_corrections_are_in_the_chain():
    names = [c.name for c in counting._CORRECTIONS]
    assert "count groups not rows" in names
    assert "restated permission scope" in names
    assert names.index("restated permission scope") < names.index("count groups not rows")
