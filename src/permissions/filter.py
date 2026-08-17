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


# The scoped table and the roles that grant access, against the real TaskedIn
# schema. TaskGroups holds the task; Tasks holds one row per assigned person;
# TaskGroupReporters attaches further people. See docs/03-phase0-data-summary.md.
SCOPED_TABLE = "TaskGroups"


def sql_permission_condition(user_id: str, include_reporters: bool | None = None) -> str:
    """Return the SQL WHERE fragment scoping counting queries to permitted rows.

    Added by our code to every generated query. The model is never asked to
    include it, because a model told to always include something will
    occasionally forget, and forgetting once means showing someone another
    person's data.

    Deleted rows are excluded here as well as by the query, because a deleted task
    contributing to a count is both a wrong number and a disclosure of work that was
    withdrawn.
    """
    if not user_id or not user_id.strip():
        raise MissingIdentityError(
            "sql_permission_condition requires a non-empty user_id; refusing to build an unscoped query"
        )

    if include_reporters is None:
        from src import config

        include_reporters = config.get("permissions", "include_reporters", default=False)

    # Written as IN (subquery) rather than a correlated EXISTS. Both are correct, but
    # EXISTS is evaluated once per candidate row and defeats the indexes: on the real
    # data that was 225 seconds against 0.24 for the same answer. A permission check
    # that times out is a permission check nobody keeps.
    clauses = [
        f"{SCOPED_TABLE}.TaskGroupCreatorId = :permitted_user_id",
        (
            f"{SCOPED_TABLE}.Id IN (SELECT TaskGroupId FROM Tasks "
            "WHERE AssigneeId = :permitted_user_id "
            "AND (IsDeleted = 0 OR IsDeleted IS NULL))"
        ),
    ]

    if include_reporters:
        clauses.append(
            f"{SCOPED_TABLE}.Id IN (SELECT TaskGroupId FROM TaskGroupReporters "
            "WHERE ReporterId = :permitted_user_id "
            "AND (IsDeleted = 0 OR IsDeleted IS NULL))"
        )

    # A deleted task group is excluded here rather than left to the generated query.
    # The model is told to exclude them and mostly does, but "mostly" is the same
    # standard we refuse to accept for the permission check itself, and for the same
    # reason: a deleted group counted is both a wrong number and a disclosure of work
    # that was withdrawn. Measured on the real data, leaving it to the model let 15
    # deleted groups into one identity's completed-task count.
    visible = "(" + " OR ".join(clauses) + ")"
    return f"({visible} AND ({SCOPED_TABLE}.IsDeleted = 0 OR {SCOPED_TABLE}.IsDeleted IS NULL))"


def can_see_task(user_id: str, creator_id: str, assignee_ids: list[str]) -> bool:
    """Direct check used by tests and by ingestion sanity checks."""
    if not user_id:
        return False
    return user_id == creator_id or user_id in assignee_ids
