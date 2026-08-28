"""A misspelling must not change whose work is counted.

The router already corrected typos before matching its own patterns. The identity
patterns did not, and they are the ones that decide whose work a number covers.

"How many tasks i have compeleted" failed to match the assignee pattern, so
`drop_unrequested_identity_filter` concluded the model had invented the assignee
condition and stripped it. The answer was 7,890, every completed task the person can
see, where the answer is 155, the ones they completed. Nothing in the output said a
word had been missed.

The safe direction matters here and is why moderate tolerance is acceptable. Matching
too eagerly keeps or adds an assignee condition, which narrows inside a scope our code
applies anyway: the count comes out too small and the criteria line says so. Matching
too little strips it, and the count silently covers everybody.
"""

from __future__ import annotations

import pytest

from src.router.spelling import normalise_for_routing
from src.sql import identity_filter

MISSPELLED_ASSIGNEE = [
    "how many tasks i have compeleted",
    "how many tasks i have compelted",
    "how many tasks i have completd",
    "how many tasks i compeleted",
    "how many i have finsihed",
    "how mnay taks are asigned to me",
]

MISSPELLED_CREATOR = [
    "how many tasks i have creaed",
    "how many tasks i creatd",
    "how many tasks i have craeted",
]

# Loose possession, however it is spelled. These mean everything the person can see,
# and a speller that turned them into a role would make every count too small.
STILL_LOOSE = [
    "how many tasks do I have",
    "how many tasks do I have that are done?",
    "how many of my tasks started in 2020",
    "عندي كام تاسك إجمالاً؟",
]


@pytest.mark.parametrize("question", MISSPELLED_ASSIGNEE)
def test_a_misspelled_verb_still_names_the_assignee_role(question):
    assert identity_filter._requested(question, "AssigneeId")


@pytest.mark.parametrize("question", MISSPELLED_CREATOR)
def test_a_misspelled_verb_still_names_the_creator_role(question):
    assert identity_filter._requested(question, "TaskGroupCreatorId")


@pytest.mark.parametrize("question", STILL_LOOSE)
def test_loose_possession_is_not_turned_into_a_role(question):
    assert not identity_filter._requested(question, "AssigneeId")
    assert not identity_filter._requested(question, "TaskGroupCreatorId")


def test_the_correction_is_the_same_every_time():
    """It scanned a set and returned the first match, so the result varied by run."""
    corrected = {normalise_for_routing("how many tasks i have compeleted") for _ in range(20)}
    assert corrected == {"how many tasks i have completed"}


@pytest.mark.parametrize(
    ("typo", "expected"),
    [
        ("how many tasks i have compeleted", "completed"),
        ("how mnay tasks", "many"),
        ("lsit my tasks", "list"),
        ("how many taskes", "tasks"),
    ],
)
def test_the_word_is_corrected_to_the_closest_one(typo, expected):
    assert expected in normalise_for_routing(typo)


@pytest.mark.parametrize(
    "question",
    [
        # A correctly spelled word must survive. Returning the first near miss instead
        # of the exact match rewrote "task 2753" into "tasks 2753".
        "what is the title of task 2753",
        "task #2272092 tell me its description",
        "how many tasks are assigned to me",
        "the number of tasks",
        "show me the list",
        "much of the work",
        # Not vocabulary, and not to be rewritten into it.
        "tell me about tactics",
        "what happened with the contract",
    ],
)
def test_words_that_are_already_right_are_left_alone(question):
    for word in question.split():
        if word.isalpha() and len(word) >= 4:
            assert word in normalise_for_routing(question), f"{word!r} was rewritten"


# ---------------------------------------- ordinary words a corrector must not touch

# The correction is one edit on a short word, and short words collide. "Last" is one
# letter from "list", and rewriting it turned "last month" into "list month", which
# stopped every relative period being recognised: an over-eager speller broke more
# than the typos it fixed.
#
# Every entry below is a word that appears in real questions and sits within the
# tolerance of something in the vocabulary.

MUST_SURVIVE = [
    "last month",
    "last year",
    "what did I complete last year",
    "the next task",
    "the most tasks",
    "the best one",
    "how many days",
    "what is the task name",
    # These mean a person rather than a state, and rewriting them stopped a question
    # about who somebody is being recognised as one.
    "tell me the assignee names",
    "who is the creator of this task",
]


@pytest.mark.parametrize("question", MUST_SURVIVE)
def test_an_ordinary_word_is_never_rewritten_into_the_vocabulary(question):
    assert normalise_for_routing(question) == question


def test_the_longer_target_wins_a_tie():
    """ "Taks" is a dropped letter from "tasks" more often than a stray one on "task"."""
    assert "tasks" in normalise_for_routing("how mnay taks are asigned to me")


# ------------------------------------------- one normaliser, used by every matcher

# The correction lived beside the router alone, so the router understood "compeleted"
# and the guard deciding whether a state was asked for did not. The state condition
# was stripped and 155 became 873. Every matcher now shares one normaliser, and this
# asserts they agree rather than trusting that they do.


@pytest.mark.parametrize(
    "question",
    [
        "how many tasks i have compeleted",
        "how mnay taks are asigned to me",
        "how many tasks i have creaed",
    ],
)
def test_every_matcher_sees_the_same_corrected_question(question):
    from src.sql.date_filter import names_a_period
    from src.sql.question_scope import names_another_person
    from src.sql.state_filter import names_a_state

    corrected = normalise_for_routing(question)
    assert corrected != question, "the question under test has to contain a typo"

    # Each of these matches against the normalised form, so each must reach the same
    # verdict on the misspelled question as on the corrected one.
    assert names_a_state(question) == names_a_state(corrected)
    assert names_a_period(question) == names_a_period(corrected)
    assert names_another_person(question, "901") == names_another_person(corrected, "901")
    for column in ("AssigneeId", "TaskGroupCreatorId"):
        assert identity_filter._requested(question, column) == identity_filter._requested(
            corrected, column
        )
