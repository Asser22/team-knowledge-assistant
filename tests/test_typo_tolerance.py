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
