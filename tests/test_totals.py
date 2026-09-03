"""The totals written by hand, which exist to disagree with the assistant.

They are the reference every counting check is measured against, so a fault in them is
worse than a fault in the thing they check: it makes a wrong answer look right. What
matters is the deleted rows and the double counting, because both are silent.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from src.sql import totals

SCHEMA = """
CREATE TABLE TaskGroups (Id INTEGER PRIMARY KEY, TaskGroupCreatorId INTEGER, IsDeleted INTEGER);
CREATE TABLE Tasks (Id INTEGER PRIMARY KEY, TaskGroupId INTEGER, AssigneeId INTEGER,
                    TaskStateId INTEGER, IsDeleted INTEGER);
CREATE TABLE TaskStates (Id INTEGER PRIMARY KEY, Title TEXT);
"""


@pytest.fixture
def engine(tmp_path):
    def build(groups, tasks):
        path = tmp_path / "totals.db"
        connection = sqlite3.connect(path)
        connection.executescript(SCHEMA)
        connection.execute("INSERT INTO TaskStates VALUES (1, 'New'), (2, 'Completed')")
        connection.executemany("INSERT INTO TaskGroups VALUES (?, ?, ?)", groups)
        connection.executemany("INSERT INTO Tasks VALUES (?, ?, ?, ?, ?)", tasks)
        connection.commit()
        connection.close()
        return create_engine(f"sqlite:///{path}")

    return build


class TestHandWrittenTotalsCase:
    def test_the_four_totals_for_somebody_who_creates_and_is_assigned(self, engine):
        found = totals.for_user(
            engine(
                groups=[(1, 900, 0), (2, 900, 0), (3, 901, 0)],
                tasks=[(1, 1, 900, 2, 0), (2, 3, 900, 1, 0)],
            ),
            "900",
        )

        assert found == {"created": 2, "assigned": 2, "visible": 3, "completed": 1}

    def test_a_group_with_several_tasks_is_one_group(self, engine):
        # Counting rows rather than groups is the fault that reported 10,379 completed
        # tasks out of 622 visible: a group with eight tasks in it counted eight times.
        found = totals.for_user(
            engine(
                groups=[(1, 999, 0)],
                tasks=[(i, 1, 900, 2, 0) for i in range(1, 9)],
            ),
            "900",
        )

        assert found["assigned"] == 1
        assert found["completed"] == 1

    def test_deleted_groups_and_deleted_tasks_are_both_excluded(self, engine):
        found = totals.for_user(
            engine(
                groups=[(1, 900, 0), (2, 900, 1), (3, 999, 0)],
                tasks=[(1, 1, 900, 2, 0), (2, 3, 900, 2, 1)],
            ),
            "900",
        )

        assert found["created"] == 1
        assert found["assigned"] == 1
        assert found["completed"] == 1
        assert found["visible"] == 1

    def test_work_created_and_assigned_to_the_same_person_is_visible_once(self, engine):
        found = totals.for_user(
            engine(groups=[(1, 900, 0)], tasks=[(1, 1, 900, 1, 0)]),
            "900",
        )

        assert found["created"] == 1
        assert found["assigned"] == 1
        assert found["visible"] == 1

    def test_completed_can_never_exceed_assigned(self, engine):
        found = totals.for_user(
            engine(
                groups=[(1, 999, 0), (2, 999, 0)],
                tasks=[(1, 1, 900, 2, 0), (2, 2, 900, 1, 0)],
            ),
            "900",
        )

        assert found["completed"] <= found["assigned"]

    def test_somebody_with_nothing_gets_zeros_rather_than_an_error(self, engine):
        found = totals.for_user(engine(groups=[(1, 999, 0)], tasks=[(1, 1, 999, 1, 0)]), "900")

        assert found == {"created": 0, "assigned": 0, "visible": 0, "completed": 0}

    def test_every_total_has_a_label_for_the_demonstration_to_print(self):
        for name, (label, sql) in totals.BY_HAND.items():
            assert label and not label.startswith(name.upper())
            assert ":u" in sql
            assert sql.lstrip().upper().startswith("SELECT")
