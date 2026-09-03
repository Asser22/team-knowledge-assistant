"""The four totals behind the counting answers, written by hand.

These exist to disagree with the assistant. They are written once, here, and used both
by the tool that prints them during a demonstration and by the check that compares them
against what the assistant answers. Two copies of a query that are meant to agree stop
agreeing the first time one of them is edited, and a check that compares an answer
against a stale copy of the truth is worse than no check, because it passes.

Nothing here goes near the model. Every one is a plain aggregate a person can read.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

_NOT_DELETED_GROUP = "(g.IsDeleted = 0 OR g.IsDeleted IS NULL)"
_NOT_DELETED_TASK = "(t.IsDeleted = 0 OR t.IsDeleted IS NULL)"

# Keyed by the name the checks use, carrying the label the demonstration prints.
BY_HAND: dict[str, tuple[str, str]] = {
    "created": (
        "task groups created",
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = :u "
        "AND (IsDeleted = 0 OR IsDeleted IS NULL)",
    ),
    "assigned": (
        "task groups assigned",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        f"WHERE t.AssigneeId = :u AND {_NOT_DELETED_TASK} AND {_NOT_DELETED_GROUP}",
    ),
    "visible": (
        "visible (created or assigned)",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g WHERE {_NOT_DELETED_GROUP} "
        "AND (g.TaskGroupCreatorId = :u OR g.Id IN "
        "(SELECT TaskGroupId FROM Tasks WHERE AssigneeId = :u "
        "AND (IsDeleted = 0 OR IsDeleted IS NULL)))",
    ),
    "completed": (
        "assigned and completed",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        f"JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :u "
        f"AND s.Title = 'Completed' AND {_NOT_DELETED_TASK} AND {_NOT_DELETED_GROUP}",
    ),
}


def for_user(engine: Engine, user_id: str) -> dict[str, int]:
    """Every total for one person, by its short name."""
    with engine.connect() as connection:
        return {
            name: int(connection.execute(text(sql), {"u": user_id}).scalar() or 0)
            for name, (_, sql) in BY_HAND.items()
        }
