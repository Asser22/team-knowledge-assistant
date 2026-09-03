"""Checking a count against the scope it says it counted.

Every other guard here fixes a mechanism the model got wrong, and each was written
after that mechanism produced a wrong number. There have been eleven. The next wrong
number will come from a mechanism nobody has thought of, and no guard will see it,
because a guard only recognises what it was built to recognise.

This checks the answer rather than the query, which is why it does not need to know
how the fault was produced. The invariant is arithmetic: a condition on a state, a
date, a deadline or a progress figure can only remove rows, so a count may equal the
scope it names and may not exceed it.

The cases below are the historic failures. Four separate mechanisms, one check.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from src.sql.sanity import (
    _scope_of,
    countable_figure,
    every_figure_checked,
    is_a_count,
    warning_for,
)

SCOPE = " within the tasks you can see, meaning you created them or they are assigned to you"


@pytest.fixture
def engine(tmp_path):
    """One person: 4 tasks assigned, 10 created, 12 visible."""
    path = tmp_path / "sanity.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, TaskGroupCreatorId INTEGER, IsDeleted INTEGER);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER, IsDeleted INTEGER);"
    )
    connection.executemany(
        "INSERT INTO TaskGroups VALUES (?, ?, 0)", [(i, 901) for i in range(1, 11)]
    )
    connection.executemany(
        "INSERT INTO TaskGroups VALUES (?, ?, 0)", [(i, 902) for i in range(11, 13)]
    )
    connection.executemany("INSERT INTO Tasks VALUES (?, 901, 0)", [(i,) for i in (1, 2, 11, 12)])
    connection.commit()
    connection.close()
    return create_engine(f"sqlite:///{path}")


@pytest.mark.parametrize(
    ("criteria", "count", "why"),
    [
        # 622 completed for somebody holding 238 tasks. The original demonstration.
        (f"tasks assigned to you, with state Completed;{SCOPE}", 5, "more completed than assigned"),
        # a count restricted to one person's own work that covered everybody's
        (f"tasks assigned to you;{SCOPE}", 11, "more assigned than assigned"),
        # the whole visible scope reported as work the person raised
        (f"tasks created by you;{SCOPE}", 12, "more created than created"),
        # work owed by somebody, larger than what they hold
        (f"tasks assigned to you, with state other than Completed;{SCOPE}", 9, "owed exceeds held"),
    ],
)
def test_a_count_exceeding_its_own_scope_is_flagged(engine, criteria, count, why):
    warning = warning_for(engine, "901", criteria, count)
    assert warning is not None, why
    assert "does not add up" in warning
    assert str(count) in warning


@pytest.mark.parametrize(
    ("criteria", "count"),
    [
        (f"tasks assigned to you;{SCOPE}", 4),  # exactly the scope
        (f"tasks assigned to you, with state Completed;{SCOPE}", 3),
        (f"tasks created by you;{SCOPE}", 10),
        (f"tasks created by you;{SCOPE}", 7),
        (SCOPE.strip(), 12),
        (SCOPE.strip(), 0),
    ],
)
def test_a_count_within_its_scope_passes(engine, criteria, count):
    """A count may equal its scope. Flagging that would flag every unfiltered total."""
    assert warning_for(engine, "901", criteria, count) is None


def test_a_count_with_no_number_is_not_checked(engine):
    """A list or a title has no count to compare."""
    assert warning_for(engine, "901", f"tasks assigned to you;{SCOPE}", None) is None


def test_no_criteria_means_nothing_to_check(engine):
    assert warning_for(engine, "901", "", 999) is None


def test_a_missing_database_does_not_withhold_an_answer():
    """A figure that cannot be computed is not a reason to refuse to answer."""
    broken = create_engine("sqlite:////nowhere/at/all.db")
    assert warning_for(broken, "901", f"tasks assigned to you;{SCOPE}", 999) is None


@pytest.mark.parametrize(
    ("criteria", "expected"),
    [
        (f"tasks assigned to you;{SCOPE}", "assigned to you"),
        (f"tasks created by you;{SCOPE}", "created by you"),
        (f"tasks assigned to you, with state Completed;{SCOPE}", "assigned to you"),
        (SCOPE.strip(), "everything you can see"),
        (f"tasks starting from 2021-01-01;{SCOPE}", "everything you can see"),
    ],
)
def test_the_scope_is_read_from_the_question_s_own_conditions(criteria, expected):
    """The permission clause names both roles on every answer, so it is excluded.

    Reading the whole sentence would match "assigned to you" every time and give every
    count the narrowest bound, flagging correct answers.
    """
    assert _scope_of(criteria) == expected


# An identifier is not a count, and the bound below is arithmetic about counts.
#
# Asked for the last task they completed, somebody was shown the right answer under a
# warning that it did not add up: the row carried Id 105,076 and they can see 5,644
# task groups, so the check read the identifier as a count and called a correct answer
# unreliable. A task numbered above the number of task groups is perfectly ordinary.


@pytest.mark.parametrize(
    "column",
    ["Id", "TaskGroups.Id", "TaskGroupId", "AssigneeId", "t.TaskStateId"],
)
def test_an_identifier_column_is_not_a_count(column):
    assert not is_a_count(column)


@pytest.mark.parametrize(
    "column",
    [
        # Ends in Id and is a count, which is why the parenthesis is read first.
        "COUNT(DISTINCT TaskGroups.Id)",
        "COUNT(*)",
        "SUM(CASE WHEN s.Title = 'Completed' THEN 1 ELSE 0 END)",
        "Completed",
        "Total",
    ],
)
def test_an_aggregate_or_a_plain_column_is_a_count(column):
    assert is_a_count(column)


def test_a_row_holding_only_an_identifier_offers_no_figure_to_check():
    assert countable_figure([{"Id": 105076}]) is None


def test_a_row_holding_a_count_offers_it():
    assert countable_figure([{"COUNT(DISTINCT TaskGroups.Id)": 1957}]) == 1957.0


def test_a_row_of_several_columns_offers_no_single_figure():
    assert countable_figure([{"Id": 1, "Title": "x"}]) is None


def test_an_identifier_larger_than_the_scope_is_not_reported_as_impossible(engine):
    # The whole row is checked, so the identifier has to be skipped here too.
    rows = [{"Id": 105076, "Title": "a task", "StartDate": "2021-09-13"}]

    assert every_figure_checked(engine, "900", rows) is None
