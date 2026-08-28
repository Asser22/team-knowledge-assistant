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

from src.sql.sanity import _scope_of, warning_for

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
