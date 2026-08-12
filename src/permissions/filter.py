"""The privacy filter. This is the security boundary of the whole system.

The rule (design doc 13.1): a task is visible to the person who created it and
the people assigned to it. Nobody else. Chat and voice inherit the task's rule.

This module exists in exactly one place and is used by both the search path and
the counting path. It is never duplicated, and never expressed as an instruction
to the language model.
"""

from __future__ import annotations

from datetime import datetime

from qdrant_client import models


class MissingIdentityError(ValueError):
    """Raised when a filter is requested without a usable user identity.

    Failing loudly is required: a filter that silently falls back to "no
    conditions" would return every record in the index.
    """


def permission_filter(user_id: str) -> models.Filter:
    """Return the Qdrant payload filter restricting results to what user_id may see."""
    if not user_id or not user_id.strip():
        raise MissingIdentityError(
            "permission_filter requires a non-empty user_id; refusing to build an unfiltered query"
        )

    return models.Filter(
        should=[
            models.FieldCondition(
                key="creator_id",
                match=models.MatchValue(value=user_id),
            ),
            models.FieldCondition(
                key="assignee_ids",
                match=models.MatchAny(any=[user_id]),
            ),
        ]
    )


def permission_filter_with_dates(
    user_id: str,
    start: datetime | None = None,
    end: datetime | None = None,
) -> models.Filter:
    """Permission filter, optionally narrowed to a time period.

    The permission condition is always present. The date condition is added only
    when the question implies a period.
    """
    base = permission_filter(user_id)
    if start is None and end is None:
        return base

    return models.Filter(
        must=[
            base,
            models.FieldCondition(
                key="timestamp",
                range=models.DatetimeRange(
                    gte=start.isoformat() if start else None,
                    lte=end.isoformat() if end else None,
                ),
            ),
        ]
    )


def sql_permission_condition(user_id: str) -> str:
    """Return the SQL WHERE fragment scoping counting queries to permitted rows.

    Added by our code to every generated query. The model is never asked to
    include it, because a model told to always include something will
    occasionally forget, and forgetting once means showing someone another
    person's data.
    """
    if not user_id or not user_id.strip():
        raise MissingIdentityError(
            "sql_permission_condition requires a non-empty user_id; refusing to build an unscoped query"
        )

    return (
        "(tasks.creator_id = :permitted_user_id OR EXISTS ("
        "SELECT 1 FROM task_assignees ta "
        "WHERE ta.task_id = tasks.task_id AND ta.user_id = :permitted_user_id))"
    )


def can_see_task(user_id: str, creator_id: str, assignee_ids: list[str]) -> bool:
    """Direct check used by tests and by ingestion sanity checks."""
    if not user_id:
        return False
    return user_id == creator_id or user_id in assignee_ids
