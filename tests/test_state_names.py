"""Correcting a state name the model spelled differently from the database.

State comparisons are string equality and SQLite compares strings case sensitively, so
`s.Title = 'Waiting for Approve'` matches nothing: the value stored has a small a.
There is one task in that state and the answer was 0.

That is the worst shape a wrong answer takes here. Zero is plausible, it carries no
hint that anything went wrong, and the criteria line beside it names the state
correctly, because it is read from the query rather than from the database.
"""

from __future__ import annotations

import sqlite3

import pytest

from src.sql.state_names import STATE_NAMES, correct_state_names


@pytest.mark.parametrize(
    ("written", "stored"),
    [
        ("Waiting for Approve", "Waiting for approve"),
        ("waiting for approve", "Waiting for approve"),
        ("WAITING FOR APPROVE", "Waiting for approve"),
        ("In progress", "In Progress"),
        ("in progress", "In Progress"),
        ("completed", "Completed"),
        ("CANCELLED", "Cancelled"),
        ("rejected", "Rejected"),
    ],
)
def test_a_state_spelled_differently_is_corrected(written, stored):
    rewritten, note = correct_state_names(f"WHERE s.Title = '{written}'")
    assert f"'{stored}'" in rewritten
    assert note is not None


def test_a_negation_is_corrected_too():
    rewritten, _ = correct_state_names("WHERE s.Title <> 'completed'")
    assert "<> 'Completed'" in rewritten


def test_every_literal_in_a_list_is_corrected():
    rewritten, _ = correct_state_names("WHERE s.Title IN ('cancelled','REJECTED')")
    assert "'Cancelled'" in rewritten
    assert "'Rejected'" in rewritten


def test_a_name_already_right_is_not_reported_as_changed():
    sql = "WHERE s.Title = 'Completed'"
    assert correct_state_names(sql) == (sql, None)


def test_something_that_is_not_a_state_is_left_alone():
    """Guessing at it would turn a query that returns nothing into one that lies."""
    sql = "WHERE s.Title = 'Nonsense'"
    assert correct_state_names(sql) == (sql, None)


def test_the_tasks_own_title_is_never_touched():
    """TaskGroups.Title is the task's name, and a task may well be called completed."""
    sql = "WHERE TaskGroups.Title = 'completed'"
    assert correct_state_names(sql) == (sql, None)


def test_the_names_here_are_the_names_in_the_database():
    """Written down rather than read, so a change to the table fails here loudly."""
    connection = sqlite3.connect("data/taskedin.db")
    try:
        stored = {row[0] for row in connection.execute("SELECT Title FROM TaskStates")}
    except sqlite3.Error:
        pytest.skip("the loaded database is not available")
    finally:
        connection.close()
    assert stored == set(STATE_NAMES)


def test_the_correction_makes_the_query_find_the_row(tmp_path):
    """The point of it, run against SQLite rather than checked by shape."""
    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskStates (Id INTEGER, Title TEXT);"
        "INSERT INTO TaskStates VALUES (7, 'Waiting for approve');"
    )
    query = "SELECT COUNT(*) FROM TaskStates s WHERE s.Title = 'Waiting for Approve'"
    before = connection.execute(query).fetchone()[0]
    after = connection.execute(correct_state_names(query)[0]).fetchone()[0]
    connection.close()

    assert before == 0, "the wrong capitalisation matches nothing"
    assert after == 1
