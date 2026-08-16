"""Unit tests for the permission filter, Appendix F.2.

These are blocking tests. A failure here means the security boundary is broken.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from qdrant_client import models

from src.permissions.filter import (
    MissingIdentityError,
    can_see_task,
    permission_filter,
    permission_filter_with_dates,
    sql_permission_condition,
)


def test_filter_includes_both_the_creator_condition_and_the_assignee_condition():
    result = permission_filter("user_alice")

    assert result.should is not None
    keys = {condition.key for condition in result.should}
    assert keys == {"creator_id", "assignee_ids"}


def test_creator_condition_matches_the_exact_user():
    result = permission_filter("user_alice")
    creator = next(c for c in result.should if c.key == "creator_id")
    assert creator.match.value == "user_alice"


def test_assignee_condition_matches_membership_in_the_list():
    result = permission_filter("user_alice")
    assignee = next(c for c in result.should if c.key == "assignee_ids")
    assert assignee.match.any == ["user_alice"]


def test_combining_with_a_date_range_keeps_the_permission_condition_present():
    result = permission_filter_with_dates(
        "user_alice",
        start=datetime(2026, 3, 1),
        end=datetime(2026, 3, 31),
    )

    assert result.must is not None
    assert len(result.must) == 2

    nested = [c for c in result.must if isinstance(c, models.Filter)]
    assert len(nested) == 1
    assert {c.key for c in nested[0].should} == {"creator_id", "assignee_ids"}

    timestamp_conditions = [
        c for c in result.must if isinstance(c, models.FieldCondition) and c.key == "timestamp"
    ]
    assert len(timestamp_conditions) == 1


def test_no_date_range_returns_the_bare_permission_filter():
    result = permission_filter_with_dates("user_alice")
    assert result.should is not None
    assert result.must is None


@pytest.mark.parametrize("bad_identity", ["", "   ", None])
def test_function_rejects_empty_or_missing_user_id(bad_identity):
    with pytest.raises(MissingIdentityError):
        permission_filter(bad_identity)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_identity", ["", "   ", None])
def test_sql_condition_rejects_empty_or_missing_user_id(bad_identity):
    with pytest.raises(MissingIdentityError):
        sql_permission_condition(bad_identity)  # type: ignore[arg-type]


def test_sql_condition_covers_creator_and_assignee():
    condition = sql_permission_condition("user_alice")
    assert "TaskGroupCreatorId" in condition
    assert "Tasks" in condition
    # The identity is bound as a parameter, never interpolated into the SQL text.
    assert "user_alice" not in condition
    assert ":permitted_user_id" in condition


def test_can_see_task_follows_the_stated_rule():
    assert can_see_task("user_alice", "user_alice", [])
    assert can_see_task("user_carla", "user_alice", ["user_carla"])
    assert not can_see_task("user_bassem", "user_alice", ["user_carla"])
    assert not can_see_task("", "user_alice", ["user_alice"])


def test_deleted_task_groups_are_excluded_by_the_permission_condition_itself():
    """Not left to the generated query.

    The model is told to exclude soft-deleted rows and mostly does. "Mostly" is the
    standard we refuse for the permission check, and for the same reason: a deleted
    group counted is a wrong number and a disclosure of work that was withdrawn.
    Measured on the real data, leaving it to the model let 15 deleted groups into
    one identity's completed-task count.
    """
    condition = sql_permission_condition("4352")

    assert "IsDeleted" in condition
    assert "TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL" in condition


def test_a_deleted_group_is_not_counted_even_when_the_query_forgets():
    """End to end, against a database, with a query that omits the filter."""
    from sqlalchemy import text as sql_text

    from tests.fixtures.build_test_db import build_test_db

    engine = build_test_db()
    with engine.begin() as connection:
        connection.execute(sql_text("UPDATE TaskGroups SET IsDeleted = 1 WHERE Id = 'T-1001'"))

    from src.sql import counting

    forgetful = "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"
    result = counting.answer_counting_question(
        engine, "how many tasks?", "user_alice", generated_sql=forgetful
    )

    with engine.connect() as connection:
        still_there = connection.execute(
            sql_text("SELECT COUNT(*) FROM TaskGroups WHERE IsDeleted = 1")
        ).scalar()

    assert still_there == 1, "the fixture should still hold the deleted row"
    assert result.succeeded
    visible_ids = {"T-1001"}
    assert result.single_number is not None
    # The deleted group must not be in the total, though the query never said so.
    with engine.connect() as connection:
        undeleted = connection.execute(
            sql_text(
                "SELECT COUNT(DISTINCT Id) FROM TaskGroups WHERE (IsDeleted = 0 OR "
                "IsDeleted IS NULL) AND (TaskGroupCreatorId = 'user_alice' OR Id IN "
                "(SELECT TaskGroupId FROM Tasks WHERE AssigneeId = 'user_alice'))"
            )
        ).scalar()
    assert result.single_number == undeleted, (
        f"counted {result.single_number}, expected {undeleted}; a deleted group "
        f"leaked in through a query that omitted the filter ({visible_ids})"
    )
