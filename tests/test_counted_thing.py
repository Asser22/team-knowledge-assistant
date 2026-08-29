"""A count must be about the thing the question named.

Asked "how many gf i do have", the system answered 2,277: every task group that
person could see. Asked how many cars, and how many meetings, it answered 2,277 again.
The noun made no difference to the number, and everything printed around it, the
criteria line and the sample rows, was genuine.
"""

from __future__ import annotations

import pytest

from src.sql.counted_thing import unrelated_subject

# A count of everything visible, with no condition standing for any subject.
EVERYTHING = "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"


@pytest.mark.parametrize(
    ("question", "subject"),
    [
        ("how many gf i do have", "gf"),
        ("how many cars do I have", "cars"),
        ("how many meetings do I have", "meetings"),
        ("how many hours did I spend", "hours"),
        ("how many posts go on the channel", "posts"),
        ("كام بوست مطلوب ينزل على الـ channel؟", "بوست"),
        ("how much money did I spend", "money"),
        ("كام عربيه عندي", "عربيه"),
    ],
)
def test_a_subject_this_data_does_not_hold_is_declined(question, subject):
    """One word, because that is where the head of a noun phrase sits. Reading further
    gave "posts go", which is not a subject anybody would recognise read back."""
    assert unrelated_subject(question, EVERYTHING) == subject


@pytest.mark.parametrize(
    "question",
    [
        "how many tasks do I have",
        "how many open tasks do I have",
        "how many of my tasks are completed",
        "how many attachments does task 5 have",
        "كام تاسك ليا؟",
        "عندي كام تاسك إجمالاً؟",
        "كام مهمه خلصتها",
    ],
)
def test_a_subject_this_data_holds_is_counted(question):
    assert unrelated_subject(question, EVERYTHING) is None


@pytest.mark.parametrize(
    "question",
    [
        "how many did I complete last year",
        "how many tasks did I finish in 2021",
        "how many have I finished this month",
    ],
)
def test_a_question_that_names_no_subject_is_about_tasks(question):
    """Reading has to stop at the first empty word rather than skipping past them.
    "How many did I complete last year" otherwise offers "year" as its subject and is
    refused as a question about years, when the year is a period."""
    assert unrelated_subject(question, EVERYTHING) is None


# Arabic punctuation sits in the same Unicode block as Arabic letters, so a question
# mark stays attached to the word before it. "تاسك؟" matched nothing in the list of
# things this data holds, and the count this system exists to produce was refused as a
# count of something it does not hold. Two questions in the precision harness failed
# this way, taking it from 10/10 to 8/10.
@pytest.mark.parametrize(
    "question",
    [
        "أنا خلصت كام تاسك؟",
        "كام تاسك ليا بدأت في 2019؟",
        "عندي كام تاسك إجمالاً؟",
        "how many tasks do I have?",
    ],
)
def test_punctuation_stuck_to_the_subject_does_not_hide_it(question):
    assert unrelated_subject(question, EVERYTHING) is None


# Both lists are written in lower case, and the subject was compared to them as typed.
# "HOW MANY TASKS ARE ASSIGNED TO ME" read "TASKS" as something this data does not
# hold, so the first question of the demonstration failed whenever it was typed in
# capitals, and so did anything a phone had capitalised on the way in.
@pytest.mark.parametrize(
    "question",
    [
        "HOW MANY TASKS ARE ASSIGNED TO ME",
        "How Many Tasks Do I Have",
        "How many tasks have I completed?",
    ],
)
def test_capitalisation_does_not_hide_the_subject(question):
    assert unrelated_subject(question, EVERYTHING) is None


def test_a_topic_the_query_actually_filtered_on_stands_for_itself():
    """An unusual noun is fine when the query went looking for it. The refusal is for
    a subject that never became a condition, not for a subject that is not a column."""
    filtered = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.Description LIKE '%invoices%'"
    assert unrelated_subject("how many invoices are there", filtered) is None
    assert unrelated_subject("how many invoices are there", EVERYTHING) == "invoices"


# A month that does not exist does not exist whichever query gets written for it. The
# check on the query alone was not enough: asked about month 13 on one run the model
# wrote `strftime('%m', TaskStateDate) = '13'` and it was caught, and on the next it
# wrote no month condition at all and the answer was 155, the count of everything
# completed. Whether the condition reaches the SQL is up to the model; whether the
# month exists is not.
@pytest.mark.parametrize(
    ("question", "subject"),
    [
        ("how many tasks did I complete in month 13", "month 13"),
        ("how many tasks in month 0", "month 0"),
        ("كام تاسك في الشهر 15", "month 15"),
        ("how many tasks on day 45 of the year", "day 45"),
    ],
)
def test_an_impossible_month_named_in_the_question_is_caught(question, subject):
    from src.sql.impossible_dates import impossible_date_in_question

    assert impossible_date_in_question(question) == subject


@pytest.mark.parametrize(
    "question",
    ["how many tasks in month 12", "how many tasks in month 1", "how many tasks do I have"],
)
def test_a_month_that_exists_is_left_alone(question):
    from src.sql.impossible_dates import impossible_date_in_question

    assert impossible_date_in_question(question) is None
