"""Builds a SQLite database from the JSON fixtures.

The counting path needs a real database to execute against. SQLite stands in for
the task database during the proof of concept so the safety controls, the
permission scoping, and the generated queries can all be exercised before the
real read-only connection exists. The schema matches
src/sql/schema_description.py, which is what the model is told.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

FIXTURE_DIR = Path(__file__).resolve().parent

# Mirrors the real TaskedIn schema, so the SQL safety and scoping tests exercise the
# shape the system actually meets. See docs/03-phase0-data-summary.md.
SCHEMA = [
    """
    CREATE TABLE TaskGroups (
        Id                   TEXT PRIMARY KEY,
        Title                TEXT NOT NULL,
        Description          TEXT,
        DefinitionOfDone     TEXT,
        StartDate            TEXT NOT NULL,
        EndDate              TEXT,
        LastModificationDate TEXT,
        TaskGroupCreatorId   TEXT NOT NULL,
        IsDeleted            INTEGER DEFAULT 0
    )
    """,
    """
    CREATE TABLE Tasks (
        Id            INTEGER PRIMARY KEY AUTOINCREMENT,
        TaskGroupId   TEXT NOT NULL,
        AssigneeId    TEXT NOT NULL,
        TaskStateId   INTEGER NOT NULL,
        TaskStateDate TEXT,
        StateReason   TEXT,
        IsDeleted     INTEGER DEFAULT 0
    )
    """,
    """
    CREATE TABLE TaskStates (
        Id    INTEGER PRIMARY KEY,
        Title TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE TaskGroupReporters (
        TaskGroupId TEXT NOT NULL,
        ReporterId  TEXT NOT NULL,
        IsDeleted   INTEGER DEFAULT 0
    )
    """,
]

# The eight real states, with the fixture statuses mapped onto them.
STATES = [
    (1, "New"),
    (2, "Completed"),
    (3, "In Progress"),
    (4, "Ended"),
    (5, "Draft"),
    (6, "Cancelled"),
    (7, "Waiting for approve"),
    (8, "Rejected"),
]
STATUS_TO_STATE = {
    "open": 1,
    "closed": 2,
    "in_progress": 3,
    "blocked": 7,
    "cancelled": 6,
}


def build_test_db(url: str = "sqlite://", tasks_path: Path | None = None) -> Engine:
    """Create an engine with the fixture data loaded. Defaults to in-memory."""
    tasks_path = tasks_path or FIXTURE_DIR / "tasks.json"
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))

    engine = create_engine(url)
    with engine.begin() as connection:
        for statement in SCHEMA:
            connection.execute(text(statement))

        for state_id, title in STATES:
            connection.execute(
                text("INSERT INTO TaskStates (Id, Title) VALUES (:i, :t)"),
                {"i": state_id, "t": title},
            )

        for task in tasks:
            connection.execute(
                text(
                    "INSERT INTO TaskGroups (Id, Title, Description, StartDate, EndDate, "
                    "LastModificationDate, TaskGroupCreatorId, IsDeleted) VALUES "
                    "(:Id, :Title, :Description, :StartDate, :EndDate, :Mod, :Creator, 0)"
                ),
                {
                    "Id": task["task_id"],
                    "Title": task["title"],
                    "Description": task.get("description"),
                    "StartDate": task["created_at"],
                    "EndDate": task.get("due_date"),
                    "Mod": task.get("updated_at"),
                    "Creator": task["creator_id"],
                },
            )
            # The fixture statuses are the design document's; map them onto the real
            # states so the tests exercise the join a real query has to make.
            state_id = STATUS_TO_STATE.get(task["status"], 1)
            for user_id in task["assignee_ids"]:
                connection.execute(
                    text(
                        "INSERT INTO Tasks (TaskGroupId, AssigneeId, TaskStateId, "
                        "TaskStateDate, IsDeleted) VALUES (:g, :u, :s, :d, 0)"
                    ),
                    {
                        "g": task["task_id"],
                        "u": user_id,
                        "s": state_id,
                        "d": task.get("closed_at") or task["created_at"],
                    },
                )

    return engine
