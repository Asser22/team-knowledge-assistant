"""A listed task appears once, so a list agrees with the count of the same thing.

Asked to list the tasks they had completed, somebody with 237 of them received 240
rows with titles repeated. Both figures came from the same data and the same
permission scope and they disagreed, because the count deduplicated and the list did
not.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.sql.duplicate_rows import deduplicate_rows

LISTING = (
    "SELECT TaskGroups.Title, TaskGroups.StartDate FROM TaskGroups "
    "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId "
    "WHERE t.AssigneeId = :permitted_user_id"
)


@pytest.fixture
def database(tmp_path):
    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, Title TEXT, StartDate TEXT);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER);"
        # one task group, the person assigned to it twice, which is what a repeated
        # or reassigned task looks like in this schema
        "INSERT INTO TaskGroups VALUES (1, 'Aquajet meeting', '2019-04-22');"
        "INSERT INTO Tasks VALUES (1, 901), (1, 901);"
    )
    return connection


def test_the_list_and_the_count_of_the_same_tasks_agree(database):
    counted = database.execute(
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId WHERE t.AssigneeId = 901"
    ).fetchone()[0]

    before = database.execute(LISTING, {"permitted_user_id": 901}).fetchall()
    listed, note = deduplicate_rows(LISTING)
    after = database.execute(listed, {"permitted_user_id": 901}).fetchall()

    assert counted == 1
    assert len(before) == 2, "the join repeats the task once per assignment row"
    assert len(after) == counted
    assert note is not None


def test_a_count_is_left_alone():
    """COUNT(DISTINCT x) already handles its own duplicates."""
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId"
    )
    assert deduplicate_rows(sql) == (sql, None)


def test_a_grouped_query_is_left_alone():
    """Row-level DISTINCT would change what the groups contain."""
    sql = (
        "SELECT t.AssigneeId, COUNT(*) FROM TaskGroups "
        "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId GROUP BY t.AssigneeId"
    )
    assert deduplicate_rows(sql) == (sql, None)


def test_a_query_that_never_joins_tasks_is_left_alone():
    """Nothing multiplies the rows, so DISTINCT would only be noise to read past."""
    sql = "SELECT TaskGroups.Title FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"
    assert deduplicate_rows(sql) == (sql, None)


def test_an_already_distinct_query_is_not_given_a_second_distinct():
    sql = LISTING.replace("SELECT ", "SELECT DISTINCT ", 1)
    assert deduplicate_rows(sql) == (sql, None)


def test_running_it_twice_changes_nothing_the_second_time():
    once, _ = deduplicate_rows(LISTING)
    twice, note = deduplicate_rows(once)
    assert twice == once
    assert note is None


def test_two_different_tasks_sharing_a_title_are_not_merged(tmp_path):
    """DISTINCT applies to the columns projected, not to the task.

    Adding it to "SELECT Title, StartDate" merged two genuinely different tasks that
    shared both. On the real question that turned 240 rows into 232 where the count
    was 237: nearer, still disagreeing, and now wrong in the other direction.
    """
    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, Title TEXT, StartDate TEXT);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER);"
        # two separate task groups, same title, same day, one of them assigned twice
        "INSERT INTO TaskGroups VALUES (1, 'Aquajet meeting', '2019-04-22'),"
        " (2, 'Aquajet meeting', '2019-04-22');"
        "INSERT INTO Tasks VALUES (1, 901), (1, 901), (2, 901);"
    )
    counted = connection.execute(
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId WHERE t.AssigneeId = 901"
    ).fetchone()[0]

    listed, _ = deduplicate_rows(LISTING)
    rows = connection.execute(listed, {"permitted_user_id": 901}).fetchall()
    connection.close()

    assert counted == 2
    assert len(rows) == counted, "two different tasks were merged into one"


def test_the_task_number_is_added_so_a_row_can_be_looked_up():
    listed, _ = deduplicate_rows(LISTING)
    assert listed.startswith("SELECT DISTINCT TaskGroups.Id,")


def test_a_query_already_selecting_the_task_number_does_not_get_it_twice():
    sql = (
        "SELECT TaskGroups.Id, TaskGroups.Title FROM TaskGroups "
        "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId"
    )
    listed, _ = deduplicate_rows(sql)
    assert listed.count("TaskGroups.Id,") == 1
    assert listed.startswith("SELECT DISTINCT TaskGroups.Id, TaskGroups.Title")
