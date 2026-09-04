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

from src.sql.question_scope import (
    asks_about_deleted_work,
    asks_for_a_person_name,
    asks_for_absent_data,
    names_another_person,
)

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
    "كام مرتبي",
    "what am i paid",
]

# The same nouns used as a subject rather than asked for as a value. This list was the
# reason the rule had to change: a plain list of nouns caught "what is in the password
# documentation task", an ordinary question about a task, and refused it as though the
# database held no such thing. It holds the task; it does not hold anybody's password.
MENTIONS_THE_WORD_ONLY = [
    "what is in the password documentation task",
    "how many tasks about passwords",
    "what is the wifi password",
    "how many tasks mention salary",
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


# ------------------------------------------------------- deleted work and names

# Two questions that were answered confidently and could not be. "How many tasks have
# I deleted" produced 0 above a criteria line reading "deleted rows excluded": the
# model wrote IsDeleted = 1 alongside the exclusion, a condition nothing satisfies, so
# zero was guaranteed before the query ran. And asked for the names of the people on a
# task, the model answered with a thousand task titles, because there is no table of
# people anywhere in this data.


@pytest.mark.parametrize(
    "question",
    [
        "tell me how many tasks i have deleted",
        "how many deleted tasks do i have",
        "list the removed tasks",
        "كام تاسك مسحتها",
    ],
)
def test_a_question_about_deleted_work_is_recognised(question):
    assert asks_about_deleted_work(question)


@pytest.mark.parametrize(
    "question",
    ["how many tasks have i completed", "list my tasks", "how many tasks are assigned to me"],
)
def test_an_ordinary_question_is_not_about_deleted_work(question):
    assert not asks_about_deleted_work(question)


@pytest.mark.parametrize(
    "question",
    [
        "what is the name of user 901",
        "tell me who are their names",
        "tell me the assignee names",
        "who is the creator of this task",
        "اسم اليوزر ده ايه",
    ],
)
def test_a_question_wanting_somebody_s_name_is_recognised(question):
    assert asks_for_a_person_name(question)


@pytest.mark.parametrize(
    "question",
    [
        "how many tasks are assigned to me",
        "what is the title of the last task",
        "give me a list of my tasks",
    ],
)
def test_an_ordinary_question_does_not_want_a_name(question):
    assert not asks_for_a_person_name(question)


@pytest.mark.parametrize("question", MENTIONS_THE_WORD_ONLY)
def test_a_word_used_as_a_subject_is_not_a_request_for_a_value(question):
    """These are questions about tasks and are answered from the records."""
    assert not asks_for_absent_data(question)


# ------------------------------------------- a number is a person only in context

# Two failures came from treating any long digit run as an identifier. "What is the
# name of task number 2272093" was refused as a question about another person, because
# the rule allowed "task" immediately before the digits and the word "number" sat
# between them. "You said AssignedTasks: 873" was refused for the same reason.

NOT_A_PERSON = [
    "what is the name of task number 2272093 and give me all the details",
    "task number #2272093 tell me about it",
    "task #2272092 tell me its description",
    "you said in one prompt AssignedTasks: 873",
    "the answer was 20962 and i want to check it",
    "how many tasks started in 2021",
    "ايه عنوان التاسك رقم 2753",
]

IS_A_PERSON = [
    "how many tasks has 903 completed",
    "how many tasks are assigned to user 903",
    "tasks of 903",
    "how many tasks does 903 have",
    "903 has completed how many tasks",
]


@pytest.mark.parametrize("question", NOT_A_PERSON)
def test_a_number_that_is_not_in_a_person_position_is_not_an_identifier(question):
    assert not names_another_person(question, ASKER)


@pytest.mark.parametrize("question", IS_A_PERSON)
def test_a_number_where_a_person_goes_still_is(question):
    assert names_another_person(question, ASKER)


# The words people put between the noun and the number. These were whitespace only, so
# "task with id of 105076" was read as a question about person 105076 and refused,
# while "task #5140" worked. Somebody asking about a task they had just been shown was
# told they may not ask about other people.


@pytest.mark.parametrize(
    "question",
    [
        "what is the task description of task with id of 105076 and its startdate",
        "task with id 105076 description",
        "task whose id is 105076",
        "tell me about task id 105076",
        "what is the name of task number 2272093",
        "what is the title of task #5140",
    ],
)
def test_a_task_named_with_the_words_around_its_number_is_not_a_person(question):
    assert not names_another_person(question, ASKER)


@pytest.mark.parametrize(
    "question",
    [
        # "of" straight after the noun is possession, not an identifier. Reading it as
        # a task number would hand somebody else's work to whoever asked.
        "tasks of 903",
        "task of 902",
        "how many tasks has 902 completed",
        "how many tasks are assigned to 903",
        "how many tasks user 902 completed",
    ],
)
def test_a_number_naming_a_person_still_names_a_person(question):
    assert names_another_person(question, ASKER)


# A possessed noun between the possessive and the thing asked for. "My manager's
# salary" was refused as a question about somebody else's work, which tells the asker
# the figure exists and is being withheld. Pay is recorded for nobody, the asker
# included, and saying that is both truer and more useful than a boundary. The same
# correction was already carried for contact details written without the possessive.


@pytest.mark.parametrize(
    "question",
    [
        "what is my manager's salary?",
        "what is my manager's email",
        "what is my boss's pay",
        "what is their team lead's phone number",
        "what is my salary?",
        "how much is the CEO paid?",
    ],
)
def test_a_value_the_schema_does_not_hold_is_absent_whoever_it_belongs_to(question):
    assert asks_for_absent_data(question)


@pytest.mark.parametrize(
    "question",
    [
        # No personal possessive, so these are ordinary questions about real tasks.
        # "Email" is only read as a contact detail behind a possessive for this reason.
        "what was asked about the company email in job adverts",
        "What was requested about gmail on the laptops?",
        "what is in the password documentation task",
        "ايه اللي مطلوب في تفويضات البنوك؟",
    ],
)
def test_a_task_whose_subject_is_one_of_those_words_is_still_a_task(question):
    assert not asks_for_absent_data(question)
