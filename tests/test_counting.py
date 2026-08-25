"""Counting path executed against a real database, Appendix F.4.

The permission scoping tests here are blocking: a count that includes another
person's records is a privacy failure, not an accuracy problem.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from src.sql import counting, scope
from tests.fixtures.build_test_db import build_test_db


@pytest.fixture
def engine(fixture_paths):
    tasks_path, _ = fixture_paths
    return build_test_db(tasks_path=tasks_path)


def run(engine, sql: str, user_id: str):
    """Run a pre-written query through the same safety and scoping path as generated SQL."""
    return counting.answer_counting_question(engine, "test question", user_id, generated_sql=sql)


def test_a_count_executed_as_user_a_never_includes_records_belonging_only_to_user_b(
    engine, user_a, user_b
):
    everything = (
        engine.connect()
        .execute(text("SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"))
        .scalar()
    )

    as_alice = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", user_a)
    as_bassem = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", user_b)

    assert as_alice.succeeded and as_bassem.succeeded
    assert as_alice.single_number == 10
    assert as_bassem.single_number == 10
    # Neither person sees the whole company; the two sets are disjoint and complete.
    assert as_alice.single_number + as_bassem.single_number == everything


def test_counts_respect_permissions_with_additional_conditions(engine, user_a, user_b):
    as_alice = run(
        engine,
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'",
        user_a,
    )
    as_bassem = run(
        engine,
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'",
        user_b,
    )

    assert as_alice.single_number == 5  # T-1001, 1002, 1004, 1006, 1009
    assert as_bassem.single_number == 4  # T-2001, 2004, 2006, 2009


def test_a_person_assigned_but_not_creator_sees_those_tasks(engine, user_c):
    """user_carla creates nothing; she is only ever an assignee, on both people's tasks."""
    result = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", user_c)
    assert result.succeeded
    assert result.single_number == 7


def test_a_user_with_no_tasks_sees_zero_not_everything(engine):
    result = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", "user_nobody")
    assert result.succeeded
    assert result.single_number == 0


def test_the_permission_condition_is_present_in_every_executed_query(engine, user_a):
    result = run(
        engine,
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.Title LIKE '%Cairo%'",
        user_a,
    )

    assert result.sql_executed is not None
    assert scope.has_permission_condition(result.sql_executed)


def test_attempting_a_write_query_is_rejected(engine, user_a):
    result = run(engine, "DELETE FROM TaskGroups", user_a)

    assert not result.succeeded
    assert result.sql_executed is None
    assert "SELECT" in (result.rejected_reason or "")

    # The data is untouched.
    remaining = (
        engine.connect()
        .execute(text("SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"))
        .scalar()
    )
    assert remaining == 20


def test_a_query_referencing_a_table_outside_the_allow_list_is_rejected(engine, user_a):
    result = run(engine, "SELECT * FROM salaries", user_a)
    assert not result.succeeded
    assert "allow list" in (result.rejected_reason or "")


def test_a_join_within_the_allow_list_runs_and_stays_scoped(engine, user_a):
    result = run(
        engine,
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id",
        user_a,
    )
    assert result.succeeded
    assert scope.has_permission_condition(result.sql_executed or "")
    # Alice's 10 tasks with their assignee rows, never another person's tasks.
    assert (result.single_number or 0) > 0


def test_row_limit_is_applied_to_the_executed_query(engine, user_a):
    result = run(engine, "SELECT TaskGroups.Id, TaskGroups.Title FROM TaskGroups", user_a)
    assert result.succeeded
    assert "LIMIT" in (result.sql_executed or "")


def test_criteria_are_reported_so_the_number_can_be_checked(engine, user_a):
    result = run(
        engine,
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'",
        user_a,
    )
    assert result.succeeded
    assert "Completed" in result.criteria


def test_listing_tasks_returns_rows_only_from_permitted_tasks(engine, user_a, user_b):
    result = run(engine, "SELECT TaskGroups.Id FROM TaskGroups", user_a)
    returned = {str(row["Id"]) for row in result.rows}

    assert returned
    assert all(task_id.startswith("T-1") for task_id in returned)
    assert not any(task_id.startswith("T-2") for task_id in returned)


def test_invalid_sql_from_the_model_is_a_rejection_not_a_crash():
    """Gemma wrote "AND LIKE '%البنوك%'" with no column in front of it. The request
    failed outright instead of falling back to the records, so a question the data
    could have answered another way returned an error.

    A model writing invalid SQL is ordinary. It must leave the count unavailable,
    not end the request.
    """
    engine = build_test_db()

    result = counting.answer_counting_question(
        engine,
        "how many bank tasks in May?",
        "user_alice",
        generated_sql="SELECT COUNT(*) FROM TaskGroups WHERE LIKE '%bank%'",
    )

    assert not result.succeeded
    assert result.rejected_reason and "could not run" in result.rejected_reason
    assert result.single_number is None, "an unrunnable query must not report a number"


def test_a_query_naming_a_column_that_does_not_exist_is_a_rejection_not_a_crash():
    engine = build_test_db()

    result = counting.answer_counting_question(
        engine,
        "how many?",
        "user_alice",
        generated_sql="SELECT COUNT(*) FROM TaskGroups WHERE NoSuchColumn = 1",
    )

    assert not result.succeeded
    assert result.single_number is None


def test_the_criteria_shown_do_not_contain_the_permission_internals():
    """The sentence beside the number is for the person asking, not for us.

    Taken from the scoped query, it read: "Counted using:
    (TaskGroups.TaskGroupCreatorId = :permitted_user_id OR TaskGroups.Id IN (SELECT
    TaskGroupId FROM Tasks WHERE AssigneeId = :permitted_user_id ...". That is our
    permission filter, which is always applied and which they cannot act on.
    """
    engine = build_test_db()

    result = counting.answer_counting_question(
        engine,
        "how many tasks did we complete?",
        "user_alice",
        generated_sql=(
            "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
            "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
            "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed'"
        ),
    )

    assert result.succeeded
    assert result.criteria
    for internal in (":permitted_user_id", "TaskGroupCreatorId", "AssigneeId", "SELECT"):
        assert internal not in result.criteria, f"{internal!r} leaked into what the user sees"
    # It should still say what was counted.
    assert "Completed" in result.criteria


# ------------------------------------------------------- what the number counted

# The criteria line is the only thing standing between a number and a person who
# cannot check it. Both halves have been missing at different times: first the
# permission scope, then the question's own conditions.

SCOPED = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM (SELECT * FROM TaskGroups WHERE "
    "((TaskGroups.TaskGroupCreatorId = :permitted_user_id OR TaskGroups.Id IN "
    "(SELECT TaskGroupId FROM Tasks WHERE AssigneeId = :permitted_user_id))) ) "
    "AS TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id"
)


def test_criteria_names_the_questions_own_assignee_condition():
    draft = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0)"
    )
    described = counting.describe_criteria("how many are assigned to me", draft, SCOPED)
    assert "assigned to you" in described
    assert "you can see" in described


def test_criteria_separates_completed_by_me_from_completed_anywhere():
    mine = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId "
        "WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed'"
    )
    anywhere = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed'"
    )
    a = counting.describe_criteria("how many have I completed", mine, SCOPED)
    b = counting.describe_criteria("how many tasks are completed", anywhere, SCOPED)
    assert a != b, "two different counts must not print the same criteria"
    assert "tasks assigned to you" in a
    assert "tasks assigned to you" not in b
    assert "with state Completed" in a and "with state Completed" in b


def test_criteria_reports_a_date_range():
    draft = (
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.StartDate >= '2025-01-01' "
        "AND TaskGroups.StartDate < '2026-01-01'"
    )
    described = counting.describe_criteria("how many in 2025", draft, SCOPED)
    assert "starting >= 2025-01-01 and < 2026-01-01" in described
