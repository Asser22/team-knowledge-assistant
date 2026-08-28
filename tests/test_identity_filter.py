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


# ------------------------------------------- which phrasings name a role, and which do not

# These were plain substrings until an auxiliary verb walked through them. "i created"
# was recognised, "i have created" was not, and the count came back as everything the
# person could see rather than what they created: 20,962 instead of 20,147. Nothing in
# the output suggested a word had been missed.
#
# The matrix is wide on purpose. Three marker lists in this project have been wrong by
# exactly one phrasing, and each was found by a person reading an answer rather than by
# a test.

CREATOR_PHRASINGS = [
    "how many tasks i created",
    "how many tasks i have created",
    "tasks I have created",
    "how many tasks have I created",
    "how many tasks did i create",
    "tasks created by me",
    "how many tasks I've created",
    "how many tasks i made",
    "كام تاسك أنا اللى أنشأتها؟",
    "كام تاسك انشأت",
]

ASSIGNEE_PHRASINGS = [
    "how many tasks are assigned to me",
    "how many tasks assigned to me",
    "my assigned tasks",
    "how many tasks i have completed",
    "how many tasks i completed",
    "how many tasks have I completed",
    "how many tasks I've finished",
    "how many did i finish",
    "how many tasks i closed",
    "أنا خلصت كام تاسك؟",
    "انا خلصت كام تاسك لحد دلوقتي",
]

# Loose possession. These mean everything the person can see, which our own code
# already applies, and narrowing them to assignment makes the count too small.
NEITHER_PHRASINGS = [
    "how many tasks do I have",
    "how many tasks do I have that are done?",
    "how many of my tasks started in 2020",
    "عندي كام تاسك إجمالاً؟",
    "كام تاسك ليا بدأت في 2019؟",
    "how many tasks are there",
    "how many tasks were rejected",
    "what is my salary",
]


@pytest.mark.parametrize("question", CREATOR_PHRASINGS)
def test_these_phrasings_ask_about_work_the_person_created(question):
    assert identity_filter._requested(question, "TaskGroupCreatorId")


@pytest.mark.parametrize("question", ASSIGNEE_PHRASINGS)
def test_these_phrasings_ask_about_work_assigned_to_the_person(question):
    assert identity_filter._requested(question, "AssigneeId")


@pytest.mark.parametrize("question", NEITHER_PHRASINGS)
def test_these_phrasings_name_no_role_at_all(question):
    assert not identity_filter._requested(question, "AssigneeId")
    assert not identity_filter._requested(question, "TaskGroupCreatorId")


def test_the_creator_condition_survives_an_auxiliary_verb():
    """The exact failure: 20,962 returned where 20,147 was the answer."""
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id "
        "AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
    )
    assert "TaskGroupCreatorId = :permitted_user_id" in dropped(
        sql, "How many tasks i have created"
    )


def test_a_predicate_inside_a_subquery_is_never_removed():
    """The OR guard reads a predicate's neighbours, which is not enough here.

    A model wrote this for "how many tasks I have assigned and created":

        WHERE TaskGroupCreatorId = :permitted_user_id
           OR EXISTS (SELECT 1 FROM Tasks t
                       WHERE t.TaskGroupId = TaskGroups.Id
                         AND t.AssigneeId = :permitted_user_id)

    The assignee predicate is joined by AND to its neighbours, so the guard saw
    nothing and allowed the removal. What was left asked whether the task group has
    any assignment at all, true of nearly all of them, and the count came back as
    20,962 rather than 20,147. The removal was local; its effect was not.
    """
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id "
        "OR EXISTS (SELECT 1 FROM Tasks t WHERE t.TaskGroupId = TaskGroups.Id "
        "AND t.AssigneeId = :permitted_user_id)"
    )
    assert "t.AssigneeId = :permitted_user_id" in dropped(sql, "how many tasks do I have")


def test_a_predicate_in_the_where_clause_is_still_removed():
    """The subquery rule must not switch the whole module off."""
    sql = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId "
        "WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed'"
    )
    assert "t.AssigneeId" not in dropped(sql, "how many tasks do I have that are done")


@pytest.mark.parametrize(
    "question",
    [
        "how many tasks i have done",
        "how many tasks have I done",
        "how many did i do",
        "how many tasks i worked on",
        "how many tasks i handled",
        "how many tasks i have to do",
        "عليا كام تاسك",
    ],
)
def test_doing_work_names_the_assignee_role(question):
    """ "How many tasks I have done" returned 7,890 where the answer was 155."""
    assert identity_filter._requested(question, "AssigneeId")


@pytest.mark.parametrize(
    "question",
    ["how many of my tasks are overdue", "how many of my tasks are late", "am i late on anything"],
)
def test_a_missed_deadline_is_owed_work(question):
    """Nobody is late on work that was never theirs.

    By the letter of the loose-possession rule "my tasks" means everything visible, and
    by the letter of it the answer was every unfinished task the person could see:
    13,075, most of them belonging to other people.
    """
    assert identity_filter._requested(question, "AssigneeId")


# ------------------------------------------ the asker's own number, written out

# Asked "how many tasks user <id> has completed" by employee <id>, the model wrote
# `AssigneeId = <id>`. The safety rule refuses any literal in an identity column, so
# the question was refused with a message saying the query decides whose work to count
# from somebody who is not the person asking. It was the person asking.


def test_your_own_number_becomes_the_parameter():
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = 901"
    rewritten, note = identity_filter.substitute_own_identifier(sql, "901")
    assert "t.AssigneeId = :permitted_user_id" in rewritten
    assert "901" not in rewritten
    assert note is not None


def test_somebody_else_s_number_is_left_for_the_safety_check():
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = 902"
    assert identity_filter.substitute_own_identifier(sql, "901") == (sql, None)


def test_a_longer_number_beginning_with_yours_is_not_yours():
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = 9017"
    assert identity_filter.substitute_own_identifier(sql, "901") == (sql, None)


def test_the_creator_column_is_covered_too():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroupCreatorId = 901"
    rewritten, _ = identity_filter.substitute_own_identifier(sql, "901")
    assert "TaskGroupCreatorId = :permitted_user_id" in rewritten


def test_a_query_already_using_the_parameter_is_unchanged():
    sql = "SELECT COUNT(*) FROM Tasks t WHERE t.AssigneeId = :permitted_user_id"
    assert identity_filter.substitute_own_identifier(sql, "901") == (sql, None)


def test_substitution_happens_after_removal_not_before():
    """Order, asserted rather than left to a comment.

    Running the substitution first turned the literal into the bind parameter, which
    the removal step then stripped because "user <id> has completed" does not read as
    naming a role. The answer became every completed task the person could see.
    """
    sql = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId "
        "WHERE t.AssigneeId = 901 AND s.Title = 'Completed'"
    )
    question = "how many tasks user 901 has completed"

    after_removal, _ = identity_filter.drop_unrequested_identity_filter(sql, question)
    assert "t.AssigneeId = 901" in after_removal, "a literal must be invisible to the removal"

    final, _ = identity_filter.substitute_own_identifier(after_removal, "901")
    assert "t.AssigneeId = :permitted_user_id" in final


@pytest.mark.parametrize(
    "question",
    [
        "عندي كام مهمه متأخره؟",
        "عندي كام تاسك متاخره",
        "متاخر عليا كام تاسك",
        "how many of my tasks are overdue",
    ],
)
def test_overdue_names_the_assignee_role_in_both_languages(question):
    """ "عندي كام مهمه متأخره" answered 13,066 where the English phrasing answered 718."""
    assert identity_filter._requested(question, "AssigneeId")


# ------------------------------------------- the creator condition, added when missing

# Adding a missing condition covered the assignee only, on the reasoning that the
# creator column lives on TaskGroups, needs no join, and had not been seen dropped.
# Then "كام تاسك انا اللي عملتها" came back as 20,962, the whole visible scope, where
# the answer is 20,147.

CREATOR_QUESTIONS = [
    "كام تاسك انا اللي عملتها",
    "كام تاسك أنا اللى أنشأتها؟",
    "how many tasks i have created",
    "how many tasks did i create",
]


@pytest.mark.parametrize("question", CREATOR_QUESTIONS)
def test_a_missing_creator_condition_is_added(question):
    sql = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
    )
    rewritten, note = identity_filter.add_requested_identity_filter(sql, question)
    assert "TaskGroupCreatorId = :permitted_user_id" in rewritten
    assert note is not None


def test_a_creator_condition_already_there_is_not_added_twice():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id"
    assert identity_filter.add_requested_identity_filter(sql, "how many tasks i created") == (
        sql,
        None,
    )


@pytest.mark.parametrize(
    "question",
    ["how many tasks do I have", "عندي كام تاسك إجمالاً؟", "how many tasks are assigned to me"],
)
def test_a_question_naming_no_creator_role_gains_no_creator_condition(question):
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"
    rewritten, _ = identity_filter.add_requested_identity_filter(sql, question)
    assert "TaskGroupCreatorId" not in rewritten
