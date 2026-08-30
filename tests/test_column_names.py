"""Correcting a column the model named plausibly and wrongly.

The schema description names every column the model may use, and the model still
invents near neighbours of them. Asked how many tasks they had created, it wrote
`TaskGroups.CreatedBy` on one run and `TaskGroups.CreatorId` on the next, where the
column is `TaskGroupCreatorId`. Both failed with "no such column", the count was
refused, and the question fell through to prose that reported the records do not
contain the number.

This got worse as the description got longer. Every rule in it was added because the
model broke a rule, and the cost is a prompt the model tracks less reliably: the column
names went first.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.sql.column_names import correct_column_names


@pytest.mark.parametrize(
    ("written", "correct"),
    [
        ("CreatedBy", "TaskGroupCreatorId"),
        ("CreatorId", "TaskGroupCreatorId"),
        ("CreatedById", "TaskGroupCreatorId"),
        ("OwnerId", "TaskGroupCreatorId"),
        ("AssignedTo", "AssigneeId"),
        ("AssignedToId", "AssigneeId"),
        ("StateId", "TaskStateId"),
        ("StatusId", "TaskStateId"),
        ("CompletedDate", "TaskStateDate"),
        ("ClosedDate", "TaskStateDate"),
        ("DueDate", "EndDate"),
    ],
)
def test_a_plausible_wrong_name_is_corrected(written, correct):
    rewritten, note = correct_column_names(f"SELECT COUNT(*) FROM T WHERE g.{written} = 1")
    assert f"g.{correct}" in rewritten
    assert note is not None


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = :permitted_user_id",
        "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = :permitted_user_id",
        "SELECT COUNT(*) FROM TaskGroups g WHERE g.StartDate >= '2021-01-01'",
    ],
)
def test_a_name_already_right_is_untouched(sql):
    assert correct_column_names(sql) == (sql, None)


def test_a_name_that_means_nothing_here_is_left_to_fail():
    """Guessing would turn a query that refuses into one that answers the wrong thing."""
    sql = "SELECT COUNT(*) FROM TaskGroups g WHERE g.Nonsense = 1"
    assert correct_column_names(sql) == (sql, None)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM TaskGroups",
        "SELECT DISTINCT TaskGroups.Id, TaskGroups.Title FROM TaskGroups",
        "SELECT COUNT(*) FROM Tasks t JOIN TaskStates s ON s.Id = t.TaskStateId",
        "SELECT ROUND(CAST(JULIANDAY(g.EndDate) - JULIANDAY(g.StartDate) AS INTEGER), 1) FROM TaskGroups g",
    ],
)
def test_keywords_and_table_names_are_never_rewritten(sql):
    assert correct_column_names(sql) == (sql, None)


def test_the_corrected_query_runs_where_the_original_could_not(tmp_path):
    """The failure was "no such column", so the test has to be one SQLite performs."""
    connection = sqlite3.connect(tmp_path / "columns.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, TaskGroupCreatorId INTEGER, IsDeleted INTEGER);"
        "INSERT INTO TaskGroups VALUES (1, 901, 0), (2, 902, 0);"
    )
    broken = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.CreatedBy = 901"
    with pytest.raises(sqlite3.OperationalError):
        connection.execute(broken)

    corrected, _ = correct_column_names(broken)
    assert connection.execute(corrected).fetchone()[0] == 1
    connection.close()


def test_a_creation_date_the_model_invents_is_mapped():
    """Asked for the name of the last task they created, the model wrote ORDER BY
    TaskGroups.CreatedAt, the query failed with "no such column", and a question the
    database answers in one line came back as "the records do not contain the name of
    the last task you have created"."""
    sql = "SELECT Title FROM TaskGroups WHERE CreatedBy = :u ORDER BY TaskGroups.CreatedAt DESC"
    corrected, note = correct_column_names(sql)
    assert "CreationDate" in corrected
    assert "CreatedAt" not in corrected
    assert note is not None
