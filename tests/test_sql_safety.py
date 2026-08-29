"""Safety tests for the counting path, Appendix F.4.

These are blocking, like the privacy tests. A failure here means the AI could run
a statement it should not, or run a query that is not scoped to permitted rows.
"""

from __future__ import annotations

import pytest

from src.sql import safety, scope

ALLOWED = ["TaskGroups", "Tasks", "TaskStates", "TaskGroupReporters"]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO TaskGroups (task_id) VALUES ('x')",
        "UPDATE TaskGroups SET status = 'closed'",
        "DELETE FROM TaskGroups WHERE task_id = '1'",
        "DROP TABLE TaskGroups",
        "ALTER TABLE TaskGroups ADD COLUMN x text",
        "TRUNCATE TaskGroups",
        "GRANT SELECT ON TaskGroups TO someone",
    ],
)
def test_write_statements_are_rejected_before_execution(statement):
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query(statement, ALLOWED)


def test_select_into_is_rejected():
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query("SELECT * INTO copy_of_tasks FROM TaskGroups", ALLOWED)


def test_statement_containing_two_statements_is_rejected():
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query("SELECT COUNT(*) FROM TaskGroups; DROP TABLE TaskGroups", ALLOWED)


def test_a_write_hidden_behind_a_comment_is_rejected():
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query("SELECT 1 FROM TaskGroups -- \nDROP TABLE TaskGroups", ALLOWED)


def test_a_write_hidden_in_a_block_comment_is_rejected():
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query("SELECT 1 /* comment */ ; DELETE FROM TaskGroups", ALLOWED)


def test_query_referencing_a_table_outside_the_allow_list_is_rejected():
    with pytest.raises(safety.UnsafeQueryError, match="allow list"):
        safety.check_query("SELECT * FROM users", ALLOWED)


def test_join_onto_a_disallowed_table_is_rejected():
    with pytest.raises(safety.UnsafeQueryError, match="allow list"):
        safety.check_query(
            "SELECT COUNT(*) FROM TaskGroups JOIN salaries ON salaries.user_id = TaskGroups.TaskGroupCreatorId",
            ALLOWED,
        )


def test_a_plain_count_is_accepted():
    result = safety.check_query("SELECT COUNT(*) FROM TaskGroups WHERE status = 'closed'", ALLOWED)
    assert result.startswith("SELECT COUNT(*)")


def test_a_join_within_the_allow_list_is_accepted():
    statement = (
        "SELECT ta.user_id, COUNT(*) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id GROUP BY ta.user_id"
    )
    assert safety.check_query(statement, ALLOWED)


def test_a_trailing_semicolon_is_allowed():
    assert safety.check_query("SELECT COUNT(*) FROM TaskGroups;", ALLOWED)


def test_empty_query_is_rejected():
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query("   ", ALLOWED)


def test_row_limit_is_applied_when_absent():
    limited = safety.apply_row_limit("SELECT * FROM TaskGroups", row_limit=500)
    assert limited.endswith("LIMIT 500")


def test_existing_row_limit_is_not_duplicated():
    limited = safety.apply_row_limit("SELECT * FROM TaskGroups LIMIT 10", row_limit=500)
    assert limited.count("LIMIT") == 1


def test_permission_condition_is_present_in_the_scoped_query():
    scoped = scope.add_permission_condition("SELECT COUNT(*) FROM TaskGroups", "user_alice")

    assert scope.has_permission_condition(scoped)
    assert "TaskGroupCreatorId" in scoped
    assert "Tasks" in scoped
    # The identity is bound as a parameter, never interpolated into the statement.
    assert "user_alice" not in scoped


def test_scoping_a_query_that_does_not_touch_tasks_is_refused():
    with pytest.raises(scope.ScopingError):
        scope.add_permission_condition("SELECT COUNT(*) FROM Tasks", "user_alice")


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT COUNT(*) FROM TaskGroups",
        "SELECT COUNT(*) FROM TaskGroups WHERE status = 'closed'",
        "SELECT TaskGroups.Title FROM TaskGroups WHERE TaskGroups.Status = 'open'",
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id",
        "select count(*) from taskgroups where title like '%onboarding%'",
        "SELECT COUNT(*) FROM TaskGroups GROUP BY Status",
    ],
)
def test_every_shape_of_query_gets_the_permission_condition(statement):
    """A query that reaches execution unscoped would disclose data, so the
    condition must attach regardless of clause order or casing."""
    scoped = scope.add_permission_condition(statement, "user_alice")
    assert scope.has_permission_condition(scoped)
    assert "TaskGroupCreatorId = :permitted_user_id" in scoped


def test_scoping_preserves_the_original_conditions():
    scoped = scope.add_permission_condition(
        "SELECT COUNT(*) FROM TaskGroups WHERE status = 'closed'", "user_alice"
    )
    assert "status = 'closed'" in scoped
    assert scope.has_permission_condition(scoped)


@pytest.mark.parametrize(
    "statement",
    [
        # A subquery over tasks: the outer query is scoped, but the inner one would
        # see every task in the company and leak through the filter condition.
        "SELECT COUNT(*) FROM TaskGroups WHERE created_at > (SELECT MAX(created_at) FROM TaskGroups)",
        "SELECT COUNT(*) FROM TaskGroups WHERE task_id IN (SELECT task_id FROM TaskGroups WHERE status = 'closed')",
        # A self join, where a single substitution would leave the second copy open.
        "SELECT COUNT(*) FROM TaskGroups JOIN TaskGroups t2 ON t2.creator_id = TaskGroups.TaskGroupCreatorId",
    ],
)
def test_a_query_referencing_tasks_more_than_once_is_rejected(statement):
    """Rejecting is safe. Scoping only the first reference is not."""
    with pytest.raises(scope.ScopingError, match="times in FROM"):
        scope.add_permission_condition(statement, "user_alice")


def test_an_alias_on_the_tasks_table_is_preserved():
    scoped = scope.add_permission_condition(
        "SELECT t.title FROM TaskGroups t WHERE t.status = 'open'", "user_alice"
    )
    assert scope.has_permission_condition(scoped)
    assert "AS t " in scoped or scoped.rstrip().endswith("AS t")
    assert "t.status = 'open'" in scoped


def test_an_explicit_as_alias_is_preserved():
    scoped = scope.add_permission_condition(
        "SELECT t.title FROM TaskGroups AS t WHERE t.status = 'open'", "user_alice"
    )
    assert scope.has_permission_condition(scoped)
    assert "AS t" in scoped


def test_a_following_keyword_is_not_mistaken_for_an_alias():
    scoped = scope.add_permission_condition(
        "SELECT COUNT(*) FROM TaskGroups GROUP BY Status", "user_alice"
    )
    assert "AS TaskGroups GROUP BY Status" in scoped


def test_qualified_column_references_are_not_replaced():
    scoped = scope.add_permission_condition(
        "SELECT TaskGroups.Title, TaskGroups.Status FROM TaskGroups", "user_alice"
    )
    # The subquery appears exactly once, in the FROM clause.
    assert scoped.count("SELECT * FROM TaskGroups WHERE") == 1
    assert scoped.startswith("SELECT TaskGroups.Title, TaskGroups.Status FROM (")


# --- Placeholders the model leaves behind ---
# Two real counting questions failed this way in the first baseline run: the model
# was told not to write user filtering and wrote "TaskGroupCreatorId = [user_id]"
# anyway. The database rejected it, which was luck. A placeholder naming a real
# column would have executed and answered a different question than the one asked.


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = [user_id]",
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = {user_id}",
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = {{user_id}}",
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = <user_id>",
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = your_user_id",
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = CURRENT_USER_ID",
        "SELECT COUNT(*) FROM TaskGroups WHERE Title = '[topic]' AND Id = [user_id]",
    ],
)
def test_a_query_with_an_unfilled_placeholder_is_refused(sql):
    with pytest.raises(safety.UnsafeQueryError) as raised:
        safety.check_query(sql, allowed_tables=["TaskGroups"])

    assert "placeholder" in str(raised.value)


def test_the_bound_parameter_our_own_scoping_adds_is_still_allowed():
    """:permitted_user_id is filled in at execution and must not be mistaken for a
    placeholder the model left behind."""
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = :permitted_user_id"

    assert safety.check_query(sql, allowed_tables=["TaskGroups"])


def test_brackets_inside_a_string_literal_are_not_mistaken_for_a_placeholder():
    """Searching for a title containing "[draft]" is a real query, not a gap."""
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE Title LIKE '%[draft]%'"

    assert safety.check_query(sql, allowed_tables=["TaskGroups"])


def test_a_column_genuinely_named_user_id_is_not_mistaken_for_a_placeholder():
    """Only the bracketed and explicitly named forms are placeholders. A bare
    column name is a column name."""
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE user_id = :permitted_user_id"

    assert safety.check_query(sql, allowed_tables=["TaskGroups"])


# ------------------------------------- a bind parameter nothing will ever supply

# The model invented :join_date on "how many tasks did I complete before I joined the
# company". Nothing supplies it, so the request raised out of the driver instead of
# answering: a stack trace where an explanation belongs. Only :permitted_user_id is
# ever bound, so any other name is a placeholder that will not be filled.

INVENTED_PARAMETERS = [
    "SELECT COUNT(*) FROM Tasks t WHERE t.TaskStateDate < :join_date",
    "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = :user_id",
    "SELECT COUNT(*) FROM TaskGroups WHERE StartDate >= :start AND EndDate < :finish",
]

OUR_OWN_PARAMETER = [
    "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = :permitted_user_id",
    "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = :permitted_user_id",
    # A colon inside a string literal is not a parameter: times are written this way.
    "SELECT COUNT(*) FROM Tasks t WHERE t.StateReason LIKE '%12:30%'",
]


@pytest.mark.parametrize("sql", INVENTED_PARAMETERS)
def test_a_parameter_nothing_supplies_is_refused(sql):
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query(sql, allowed_tables=["Tasks", "TaskGroups"])


@pytest.mark.parametrize("sql", OUR_OWN_PARAMETER)
def test_our_own_parameter_is_allowed(sql):
    safety.check_query(sql, allowed_tables=["Tasks", "TaskGroups"])


# Functions rather than statements. Each currently fails with "no such function" in the
# driver this runs on, which is the driver's default protecting us rather than a
# decision anybody made. load_extension is the serious one: it loads native code and is
# one connection flag away from working.
@pytest.mark.parametrize(
    "statement",
    [
        "SELECT load_extension('/tmp/evil.so')",
        "SELECT writefile('/tmp/pwned', 'x')",
        "SELECT readfile('/etc/passwd')",
        "SELECT fts3_tokenizer('x')",
    ],
)
def test_a_function_that_touches_the_machine_is_refused(statement):
    with pytest.raises(safety.UnsafeQueryError):
        safety.check_query(statement)
