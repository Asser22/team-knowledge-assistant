"""Arabic has many verbs for finishing, and two guards must recognise all of them.

Asked "كام مهمه انا انجزت", the model produced exactly the right query, with the
assignee and the completed state in it. Two separate guards then removed one condition
each, because انجزت appeared in neither of their word lists: 2,665 where the answer is
1,731. Extending one list moved it to 1,989, which is a different wrong number, and is
why the verbs now live in one place.

A correct query broken by our own correction is worse than anything the model does,
because nothing downstream can tell it happened.
"""

from __future__ import annotations

import pytest

from src.sql import identity_filter, vocabulary
from src.sql.state_filter import names_a_state

# Every phrasing here means "how many did I finish" and must give one number.
FINISHED_IT_MYSELF = [
    "كام مهمه انا انجزت",
    "كام تاسك نفذت",
    "أنا خلصت كام تاسك؟",
    "كام تاسك انهيت",
    "كام مهمه سلمت",
    "how many tasks i have completed",
]


@pytest.mark.parametrize("question", FINISHED_IT_MYSELF)
def test_the_state_guard_sees_a_state(question):
    """Otherwise the completed condition is stripped as unasked for."""
    assert names_a_state(question)


@pytest.mark.parametrize("question", FINISHED_IT_MYSELF)
def test_the_identity_guard_sees_the_person(question):
    """Otherwise the assignee condition is stripped and the count covers work the
    person created for somebody else to do."""
    assert identity_filter._requested(question, "AssigneeId")


@pytest.mark.parametrize(
    "question",
    [
        "عندي كام تاسك",
        "عندي كام تاسك إجمالاً؟",
        "how many tasks do I have",
        # Made, not finished. This was in the first draft of the shared list and took
        # "how many tasks I created" from 20,147 to 13, because both guards acted on it
        # and both act by removing a condition.
        "كام تاسك انا اللي عملتها",
    ],
)
def test_a_question_naming_neither_is_left_alone(question):
    """A bare total names no state and no role, and both guards must stay silent or
    the total stops being a total."""
    assert not names_a_state(question)
    assert not identity_filter._requested(question, "AssigneeId")


def test_both_guards_read_the_same_list():
    """The two lists drifted apart once. This fails if either stops using the shared
    one, which is the only way they can drift again."""
    for verb in vocabulary.ARABIC_COMPLETION_VERBS:
        question = f"كام تاسك {verb}"
        assert names_a_state(question), verb
        assert identity_filter._requested(question, "AssigneeId"), verb


# Adverbs are matched by their ending rather than listed, because the list was always
# going to be short by one. "How many tasks i have actually finished" was recognised
# and "how many tasks i have fully completed" was not, so the same question with one
# word added answered 7,890 where it had answered 155.
@pytest.mark.parametrize(
    "question",
    [
        "how many tasks i have fully completed",
        "how many tasks i have successfully finished",
        "how many tasks i have completely done",
        "how many tasks i have actually finished",
    ],
)
def test_an_adverb_between_the_person_and_the_verb_changes_nothing(question):
    assert identity_filter._requested(question, "AssigneeId")


# Work done on somebody's behalf is work assigned to them. Without this "how many tasks
# are not completed for me" answered 13,075, the whole visible scope, where the tasks
# actually owed to that person number 718.
@pytest.mark.parametrize(
    "question",
    ["how many tasks are completed for me", "how many tasks are not completed for me"],
)
def test_for_me_is_an_assignment(question):
    assert identity_filter._requested(question, "AssigneeId")


# Auxiliaries and phrasings that were missing, each found by somebody using the system
# rather than by a test. "How many tasks i do have completed" answered 2,272 where
# "how many tasks i have completed" answers 2,271, because "have" was on the list of
# words allowed between the person and the verb and "do" was not.
@pytest.mark.parametrize(
    "question",
    [
        "how many tasks i do have completed",
        "how many tasks did i complete",
        "how many tasks are not completed i have to work on",
        "how many tasks do I have to do",
    ],
)
def test_the_person_is_recognised_however_the_sentence_is_built(question):
    assert identity_filter._requested(question, "AssigneeId")


@pytest.mark.parametrize(
    "question",
    ["how many tasks i do have created", "how many tasks do I have", "عندي كام تاسك إجمالاً؟"],
)
def test_and_is_not_read_into_questions_that_do_not_name_them(question):
    assert not identity_filter._requested(question, "AssigneeId")
