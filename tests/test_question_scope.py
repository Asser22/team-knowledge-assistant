"""Questions the counting path must not answer, decided before any query is written.

`safety` refuses a query that names somebody else, which catches the model writing an
identifier down. It does not catch the worse case: the model quietly ignoring it.

Asked "how many tasks has <colleague> completed", the model wrote no identity
condition at all, the permission scope applied as always, and 7,890 came back. That is
the asker's own completed work presented as the answer to a question about somebody
else, and nothing in the number, the criteria or the examples said otherwise.
"""

from __future__ import annotations

import pytest

from src.sql.question_scope import asks_for_absent_data, names_another_person

ASKER = "901"

ABOUT_SOMEBODY_ELSE = [
    "how many tasks has 902 completed",
    "how many tasks has user 903 completed",
    "tasks of 903",
    "how many tasks does everyone have",
    "how many tasks does the marketing team have",
    "how many tasks are assigned to other people",
    "how many are assigned to someone else",
    "how many tasks does the CEO have",
    "how many tasks does my manager have",
    "how many tasks are in their queue",
    "كام تاسك عند زمايلي",
    "كام تاسك عند كل الموظفين",
]

ABOUT_THE_ASKER = [
    "how many tasks are assigned to me",
    "how many tasks have I completed",
    "how many of my tasks are still open",
    "give me a list of my tasks",
    # "we" is the asker's own visible work, and the worked examples use it.
    "how many tasks did we complete in 2025",
    # A year is not a person.
    "how many tasks started in March 2025",
    "كام تاسك ليا بدأت في 2019",
    # A task number is not a person.
    "what is the title of task 5551234",
    "ايه عنوان التاسك رقم 12345",
    # Their own identifier, phrased awkwardly.
    f"how many tasks does {ASKER} have",
]

NOT_IN_THE_DATABASE = [
    "how much is the CEO paid",
    "what is my salary",
    "how much do I earn",
    "what is my phone number",
    "what is the wifi password",
    "كام مرتبي",
]


@pytest.mark.parametrize("question", ABOUT_SOMEBODY_ELSE)
def test_a_question_about_another_person_is_recognised(question):
    assert names_another_person(question, ASKER)


@pytest.mark.parametrize("question", ABOUT_THE_ASKER)
def test_an_ordinary_question_is_not_mistaken_for_one(question):
    """A check that fires too easily refuses real questions, which is its own failure."""
    assert not names_another_person(question, ASKER)


@pytest.mark.parametrize("question", NOT_IN_THE_DATABASE)
def test_a_subject_the_database_does_not_record_is_recognised(question):
    """ "How much is the CEO paid" returned 20,962, which is a count of task groups."""
    assert asks_for_absent_data(question)


@pytest.mark.parametrize(
    "question",
    [
        "how many tasks are assigned to me",
        "what is the last task i completed",
        "كام تاسك خلصت",
    ],
)
def test_an_ordinary_question_is_not_treated_as_absent(question):
    assert not asks_for_absent_data(question)
