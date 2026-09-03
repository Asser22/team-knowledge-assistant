"""Choosing an identity to demonstrate with, from the data rather than from the code.

A real employee number written into a tracked file puts an identifier from the source
system into version control. These tools read one from the database instead, which
also means they work on whatever extract is loaded rather than on one particular one.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from src.sql import identities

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


class TestIdentitiesForTheInterfaceCase:
    """The list the chat page offers, which is chosen on a different rule.

    One identity is picked by completed work. A list is picked by the weakest of a
    person's three totals, because the page lets somebody switch between all of them
    and every one of them has to answer every question with a figure worth showing.
    """

    def test_somebody_who_creates_nothing_is_not_offered_first(self, tmp_path):
        # The most completed work in the loaded data belongs to somebody with no task
        # groups of their own, so "how many tasks did I create" answers zero. That is
        # correct and it reads as a broken system to anybody watching. They are still
        # listed, because everybody is, just not where the eye lands first.
        engine = _engine(
            tmp_path,
            groups=[(1, 900), (2, 900), (3, 901), (4, 901)],
            tasks=[
                # 902 finished the most and created nothing
                (1, 1, 902, 2),
                (2, 2, 902, 2),
                # 901 created two and finished one
                (3, 3, 901, 2),
                (4, 4, 901, 1),
            ],
        )

        offered = identities.for_demonstration(engine)

        assert offered[0] == "901"
        assert offered.index("902") > offered.index("901")

    def test_the_strongest_all_round_comes_first(self, tmp_path):
        engine = _engine(
            tmp_path,
            groups=[(1, 901), (2, 901), (3, 901), (4, 901), (5, 902), (6, 902)],
            tasks=[
                # 901 created four, holds three, finished two
                (1, 1, 901, 2),
                (2, 2, 901, 2),
                (3, 3, 901, 1),
                # 902 created two, holds two, finished one
                (4, 5, 902, 2),
                (5, 6, 902, 1),
            ],
        )

        assert identities.for_demonstration(engine, wanted=6)[0] == "901"

    def test_nobody_is_dropped_for_only_creating_or_only_being_assigned(self, tmp_path):
        # A short list cannot be asked as the person somebody in the room wants to see.
        # Everyone who appears at all is listed; the ordering, not the membership, is
        # what puts the useful ones first.
        engine = _engine(
            tmp_path,
            groups=[(1, 900), (2, 900)],
            tasks=[(1, 1, 901, 2), (2, 2, 901, 2)],
        )

        assert set(identities.for_demonstration(engine)) == {"900", "901"}

    def test_an_empty_database_offers_nobody_rather_than_inventing_somebody(self, tmp_path):
        assert identities.for_demonstration(_engine(tmp_path, groups=[], tasks=[])) == []

    def test_it_offers_no_more_than_asked_for(self, tmp_path):
        engine = _engine(
            tmp_path,
            groups=[(i, 900 + i) for i in range(1, 6)],
            tasks=[(i, i, 900 + i, 2) for i in range(1, 6)],
        )

        assert len(identities.for_demonstration(engine, wanted=2)) == 2
