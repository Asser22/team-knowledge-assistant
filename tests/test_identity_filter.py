"""Tests for removing an identity restriction the question did not ask for.

The four counting questions that failed on 17 August are here as cases, using the
queries the model actually produced and the numbers re-derived from the database. A
test written from an imagined failure would not have caught this one: the shape that
broke it is a query that is valid, safe, correctly scoped, and wrong.
"""

from __future__ import annotations

import pytest

from src.sql import identity_filter, safety, scope


def dropped(sql: str, question: str) -> str:
    return identity_filter.drop_unrequested_identity_filter(sql, question)[0]


def note_for(sql: str, question: str) -> str | None:
    return identity_filter.drop_unrequested_identity_filter(sql, question)[1]


# ---------------------------------------------------------------- the real failures

# q033 and q037: "how many tasks have I completed?", asked by two identities. This
# pair was the module's original misdiagnosis. The assignee restriction the model
# added was treated as an error and removed, which is how the demo produced 622
# completed tasks for a person holding 238. The verb names an act the person
# performed, so the restriction is theirs to keep.
Q033_SQL = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
    "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
    "JOIN TaskStates s ON s.Id = t.TaskStateId "
    "WHERE s.Title = 'Completed' AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
    "AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL) "
    "AND t.AssigneeId = :permitted_user_id"
)


def test_keeps_the_assignee_restriction_when_the_question_names_an_act_performed():
    result = dropped(Q033_SQL, "أنا خلصت كام تاسك؟")
    assert "AssigneeId = :permitted_user_id" in result
    assert "s.Title = 'Completed'" in result


def test_keeps_it_for_the_english_wording_too():
    for question in ("how many tasks have I completed?", "how many did I finish?"):
        assert "AssigneeId = :permitted_user_id" in dropped(Q033_SQL, question)


def test_nothing_is_reported_when_nothing_was_removed():
    assert note_for(Q033_SQL, "أنا خلصت كام تاسك؟") is None


def test_still_removes_it_when_the_question_only_claims_the_work_loosely():
    result = dropped(Q033_SQL, "how many tasks do I have that are done?")
    assert "AssigneeId = :permitted_user_id" not in result
    assert "s.Title = 'Completed'" in result
    assert "IsDeleted" in result


def test_the_removal_is_reported_so_it_appears_in_the_log():
    note = note_for(Q033_SQL, "how many tasks do I have that are done?")
    assert note is not None
    assert "AssigneeId" in note


def test_q042_date_range_survives_the_removal():
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "WHERE TaskGroups.StartDate >= '2020-01-01' AND TaskGroups.StartDate < '2021-01-01' "
        "AND t.AssigneeId = :permitted_user_id "
        "AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL)"
    )
    result = dropped(sql, "كام تاسك ليا بدأت في 2020؟")
    assert "AssigneeId" not in result
    assert "'2020-01-01'" in result and "'2021-01-01'" in result
    assert "AND AND" not in result


# ---------------------------------------------- when the question does ask for it


def test_keeps_the_restriction_when_the_question_says_assigned_to_me():
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed'"
    )
    result = dropped(sql, "How many tasks assigned to me were completed?")
    assert "t.AssigneeId = :permitted_user_id" in result


def test_keeps_the_creator_restriction_when_the_question_says_i_created_it():
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id"
    )
    result = dropped(sql, "كام تاسك أنا اللى أنشأتها؟")
    assert "TaskGroupCreatorId = :permitted_user_id" in result


def test_mine_is_not_an_assignee_marker():
    """ "my tasks" means everything the person can see, not only what was assigned.

    This is the distinction the test set draws and the reason q037 and q038 have
    different expected numbers for the same identity.
    """
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = :permitted_user_id"
    assert "AssigneeId" not in dropped(sql, "عندي كام تاسك إجمالاً؟")
    assert "AssigneeId" not in dropped(sql, "كام تاسك ليا؟")


# ---------------------------------------------------------------- safety guards


def test_leaves_an_or_joined_predicate_alone():
    """Removing a term from an OR does not widen it predictably, so it is not touched."""
    sql = (
        "SELECT COUNT(*) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        "WHERE (g.TaskGroupCreatorId = :permitted_user_id OR t.AssigneeId = :permitted_user_id)"
    )
    assert dropped(sql, "كام تاسك؟") == sql


def test_a_literal_identity_is_not_removed():
    """A hardcoded id is somebody else's data. It is left for check_query to reject."""
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = 9001"
    assert dropped(sql, "كام تاسك؟") == sql


def test_untouched_when_there_is_nothing_to_remove():
    sql = "SELECT COUNT(DISTINCT Id) FROM TaskGroups WHERE IsDeleted = 0"
    result, note = identity_filter.drop_unrequested_identity_filter(sql, "كام تاسك؟")
    assert result == sql
    assert note is None


# ------------------------------------- the output still survives the rest of the path


@pytest.mark.parametrize(
    "question",
    ["أنا خلصت كام تاسك؟", "How many tasks have I finished?", "كام تاسك ليا بدأت في 2020؟"],
)
def test_the_result_still_passes_the_safety_check_and_can_be_scoped(question):
    """The whole point of running first: whatever comes out goes through both.

    If the rewrite produced malformed SQL, check_query would raise; if it produced
    something unscopable, add_permission_condition would. Either is a rejection, which
    is safe. What must never happen is that the query becomes unscopable silently.
    """
    result = dropped(Q033_SQL, question)
    checked = safety.check_query(result)
    scoped = scope.add_permission_condition(checked, "9001")
    assert scope.has_permission_condition(scoped)


def test_only_one_and_is_consumed_when_the_predicate_has_one_on_each_side():
    sql = (
        "SELECT COUNT(*) FROM Tasks t WHERE t.IsDeleted = 0 "
        "AND t.AssigneeId = :permitted_user_id AND t.TaskStateId = 3"
    )
    result = dropped(sql, "كام تاسك؟")
    assert result.count("AND") == 1
    assert "t.IsDeleted = 0" in result and "t.TaskStateId = 3" in result


def test_a_where_left_empty_loses_the_keyword():
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = :permitted_user_id"
    result = dropped(sql, "كام تاسك؟")
    assert not result.upper().rstrip().endswith("WHERE")
    safety.check_query(result)


def test_a_where_left_empty_before_group_by_loses_the_keyword():
    sql = (
        "SELECT t.TaskStateId, COUNT(*) FROM Tasks t "
        "WHERE t.AssigneeId = :permitted_user_id GROUP BY t.TaskStateId"
    )
    result = dropped(sql, "كام تاسك لكل حالة؟")
    assert "WHERE GROUP" not in result.upper()
    safety.check_query(result)
