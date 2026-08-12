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

SCHEMA = [
    """
    CREATE TABLE tasks (
        task_id     TEXT PRIMARY KEY,
        title       TEXT NOT NULL,
        description TEXT,
        status      TEXT NOT NULL,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL,
        closed_at   TEXT,
        due_date    TEXT,
        creator_id  TEXT NOT NULL,
        client      TEXT
    )
    """,
    """
    CREATE TABLE task_assignees (
        task_id TEXT NOT NULL,
        user_id TEXT NOT NULL,
        PRIMARY KEY (task_id, user_id)
    )
    """,
]


def build_test_db(url: str = "sqlite://", tasks_path: Path | None = None) -> Engine:
    """Create an engine with the fixture data loaded. Defaults to in-memory."""
    tasks_path = tasks_path or FIXTURE_DIR / "tasks.json"
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))

    engine = create_engine(url)
    with engine.begin() as connection:
        for statement in SCHEMA:
            connection.execute(text(statement))

        for task in tasks:
            connection.execute(
                text(
                    "INSERT INTO tasks (task_id, title, description, status, created_at, "
                    "updated_at, closed_at, due_date, creator_id, client) VALUES "
                    "(:task_id, :title, :description, :status, :created_at, :updated_at, "
                    ":closed_at, :due_date, :creator_id, :client)"
                ),
                {
                    k: task.get(k)
                    for k in (
                        "task_id",
                        "title",
                        "description",
                        "status",
                        "created_at",
                        "updated_at",
                        "closed_at",
                        "due_date",
                        "creator_id",
                        "client",
                    )
                },
            )
            for user_id in task["assignee_ids"]:
                connection.execute(
                    text("INSERT INTO task_assignees (task_id, user_id) VALUES (:t, :u)"),
                    {"t": task["task_id"], "u": user_id},
                )

    return engine
