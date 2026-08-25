"""Choosing an identity to demonstrate with, from the data rather than from the code.

A real employee number written into a tracked file puts an identifier from the source
system into version control. These tools read one from the database instead, which
also means they work on whatever extract is loaded rather than on one particular one.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from scripts import identities

SCHEMA = """
CREATE TABLE TaskGroups (Id INTEGER PRIMARY KEY, TaskGroupCreatorId INTEGER, IsDeleted INTEGER);
CREATE TABLE Tasks (Id INTEGER PRIMARY KEY, TaskGroupId INTEGER, AssigneeId INTEGER,
                    TaskStateId INTEGER, IsDeleted INTEGER);
CREATE TABLE TaskStates (Id INTEGER PRIMARY KEY, Title TEXT);
"""


def _engine(tmp_path, groups, tasks):
    path = tmp_path / "identities.db"
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.execute("INSERT INTO TaskStates VALUES (1, 'New'), (2, 'Completed')")
    connection.executemany("INSERT INTO TaskGroups VALUES (?, ?, 0)", groups)
    connection.executemany("INSERT INTO Tasks VALUES (?, ?, ?, ?, 0)", tasks)
    connection.commit()
    connection.close()
    return create_engine(f"sqlite:///{path}")


def test_the_chosen_identity_has_completed_work(tmp_path):
    """Not merely the busiest one.

    In the loaded data the most prolific creator has no assignments and the busiest
    assignee has nothing completed, so both answer zero to most questions. Correctly,
    but a demonstration of zero shows nothing.
    """
    engine = _engine(
        tmp_path,
        groups=[(1, 900), (2, 900), (3, 900), (4, 900)],
        tasks=[
            # 900 created everything and is assigned nothing
            # 901 holds three assignments, none finished
            (1, 1, 901, 1),
            (2, 2, 901, 1),
            (3, 3, 901, 1),
            # 902 holds one, finished
            (4, 4, 902, 2),
        ],
    )
    assert identities.default_identity(engine) == "902"


def test_a_second_identity_is_offered_for_showing_the_permission_boundary(tmp_path):
    engine = _engine(
        tmp_path,
        groups=[(1, 900), (2, 900)],
        tasks=[(1, 1, 901, 2), (2, 2, 902, 2)],
    )
    first = identities.default_identity(engine)
    second = identities.second_identity(engine)
    assert second is not None
    assert second != first


def test_there_is_no_second_identity_when_only_one_person_has_finished_anything(tmp_path):
    engine = _engine(tmp_path, groups=[(1, 900)], tasks=[(1, 1, 901, 2)])
    assert identities.second_identity(engine) is None


def test_an_empty_database_says_so_rather_than_returning_nothing(tmp_path):
    engine = _engine(tmp_path, groups=[], tasks=[])
    with pytest.raises(SystemExit, match="no identities"):
        identities.default_identity(engine)
