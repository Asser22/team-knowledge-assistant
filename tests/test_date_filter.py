"""Removing a date range the question never asked for.

Found by demonstration. Asked "what is the last task title I completed", the model
restricted the query to the current year. The person had completed nothing that
started this year, so the answer was empty, which reads as "you have completed
nothing" rather than as "I narrowed your question and answered the narrower one".
"""

from __future__ import annotations

import pytest

from src.sql.date_filter import drop_unrequested_date_filter, names_a_period

# The query the model actually wrote for a question naming no period at all.
LAST_COMPLETED = (
    "SELECT TaskGroups.Title FROM TaskGroups "
    "JOIN Tasks AS t ON TaskGroups.Id = t.TaskGroupId "
    "JOIN TaskStates AS s ON t.TaskStateId = s.Id "
    "WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' "
    "AND TaskGroups.StartDate >= '2026-01-01' AND TaskGroups.StartDate < '2026-08-26' "
    "ORDER BY TaskGroups.StartDate DESC LIMIT 1"
)

NAMES_A_PERIOD = [
    "how many tasks in 2019",
    "كام تاسك ليا بدأت في 2019؟",
    "how many did I complete this year",
    "tasks from last month",
    "what happened in May 2019",
    "how many since March",
    "how many in the past 30 days",
    "النهاردة عندي كام تاسك",
]

NAMES_NO_PERIOD = [
    "what is the last task title i completed",
    "how many tasks have I completed",
    "أنا خلصت كام تاسك لحد دلوقتي",
    "how many tasks are assigned to me",
    "ايه اخر تاسك عملته",
    "how many tasks do I have in total",
]


@pytest.mark.parametrize("question", NAMES_A_PERIOD)
def test_these_questions_ask_for_a_period(question):
    assert names_a_period(question)


@pytest.mark.parametrize("question", NAMES_NO_PERIOD)
def test_these_questions_ask_for_no_period(question):
    """ "So far" and "until now" place no bound on anything and must not count."""
    assert not names_a_period(question)


def test_an_invented_range_is_removed():
    rewritten, note = drop_unrequested_date_filter(
        LAST_COMPLETED, "what is the last task title i completed"
    )
    assert "2026-01-01" not in rewritten
    assert "2026-08-26" not in rewritten
    assert note is not None


def test_what_the_question_did_ask_for_survives_the_removal():
    rewritten, _ = drop_unrequested_date_filter(
        LAST_COMPLETED, "what is the last task title i completed"
    )
    assert "s.Title = 'Completed'" in rewritten
    assert "t.AssigneeId = :permitted_user_id" in rewritten
    assert "ORDER BY TaskGroups.StartDate DESC" in rewritten, "ordering is not a filter"
    assert "LIMIT 1" in rewritten


def test_a_range_the_question_asked_for_is_kept():
    kept, note = drop_unrequested_date_filter(LAST_COMPLETED, "what did I complete in 2026?")
    assert kept == LAST_COMPLETED
    assert note is None


def test_a_query_with_no_dates_is_left_alone():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"
    assert drop_unrequested_date_filter(sql, "how many tasks") == (sql, None)


def test_the_rewrite_is_valid_sql_and_finds_the_row_the_range_hid(tmp_path):
    """The point of the change, run against a database rather than checked by shape."""
    import sqlite3

    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, Title TEXT, StartDate TEXT);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER, TaskStateId INTEGER);"
        "CREATE TABLE TaskStates (Id INTEGER, Title TEXT);"
        "INSERT INTO TaskStates VALUES (2, 'Completed');"
        "INSERT INTO TaskGroups VALUES (1, 'an older task', '2021-03-01');"
        "INSERT INTO Tasks VALUES (1, 901, 2);"
    )
    before = connection.execute(LAST_COMPLETED, {"permitted_user_id": 901}).fetchall()
    widened, _ = drop_unrequested_date_filter(
        LAST_COMPLETED, "what is the last task title i completed"
    )
    after = connection.execute(widened, {"permitted_user_id": 901}).fetchall()
    connection.close()

    assert before == [], "the invented range hides the only matching task"
    assert after == [("an older task",)]


@pytest.mark.parametrize(
    "question",
    [
        # "Since" is causal here, not temporal. Reading it as a period let an invented
        # date range survive into a question that named no time at all, and the answer
        # was scoped to one month of a task history going back years.
        "tell me the assignees since i want to see who was on that task",
        "my last task i worked on since i want to see who was on it",
    ],
)
def test_since_meaning_because_is_not_a_period(question):
    assert not names_a_period(question)


@pytest.mark.parametrize(
    "question",
    ["how many since March", "how many since 2020", "what changed since yesterday"],
)
def test_since_followed_by_a_time_still_is(question):
    assert names_a_period(question)


# ------------------------------------------------------------ deadlines are not periods

# The guard removed a correct condition. Asked "how many of my tasks are overdue", the
# model wrote exactly the right query, comparing EndDate against the reference date,
# and this stripped it because "overdue" names no period. The answer became the count
# of everything unfinished: 13,075 where it should be 718.
#
# A comparison against EndDate is a deadline test. The deadline is the subject of the
# question, not a window invented around it, and the fault this guard exists for has
# only ever been an invented range over the task's own start date.

OVERDUE = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
    "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
    "JOIN TaskStates s ON s.Id = t.TaskStateId "
    "WHERE t.AssigneeId = :permitted_user_id AND TaskGroups.EndDate < '2026-08-26' "
    "AND s.Title <> 'Completed'"
)


@pytest.mark.parametrize(
    "question",
    [
        "how many of my tasks are overdue",
        "what is late",
        "what is due",
        "عندي كام تاسك متأخرة",
        "how many did i miss the deadline on",
    ],
)
def test_a_deadline_question_keeps_its_deadline(question):
    kept, note = drop_unrequested_date_filter(OVERDUE, question)
    assert kept == OVERDUE
    assert note is None


def test_a_deadline_is_never_stripped_even_when_no_period_is_named():
    """EndDate is not in the columns this guard touches, whatever the question says."""
    kept, note = drop_unrequested_date_filter(OVERDUE, "how many tasks are assigned to me")
    assert "TaskGroups.EndDate < '2026-08-26'" in kept
    assert note is None


def test_an_invented_start_date_range_is_still_removed():
    """The rule this guard exists for has to keep working."""
    sql = OVERDUE + " AND TaskGroups.StartDate >= '2026-01-01'"
    rewritten, note = drop_unrequested_date_filter(sql, "how many of my tasks are overdue")
    assert "StartDate" not in rewritten
    assert "TaskGroups.EndDate < '2026-08-26'" in rewritten
    assert note is not None


# A restriction written through strftime, which the plain pattern does not see. Asked
# for the average number of tasks per month, a question naming no month at all, the
# model wrote the count of one hardcoded month over the number of months and answered
# 0.75. Nothing had asked about January 2023 and nothing on screen mentioned it.
AVERAGE = (
    "SELECT CAST(SUM(CASE WHEN strftime('%Y-%m', TaskGroups.StartDate) = '2023-01' "
    "THEN 1 ELSE 0 END) AS REAL) / COUNT(DISTINCT strftime('%Y-%m', TaskGroups.StartDate)) "
    "FROM TaskGroups"
)


def test_a_period_the_question_never_named_is_reported():
    from src.sql.date_filter import invented_period_in

    found = invented_period_in(AVERAGE, "what is the average number of tasks per month")
    assert found is not None
    assert "2023-01" in found


def test_a_question_that_names_the_period_keeps_it():
    from src.sql.date_filter import invented_period_in

    assert invented_period_in(AVERAGE, "how many tasks in January 2023") is None


def test_grouping_by_month_is_not_a_restriction_to_one():
    """ "Which month was my busiest" groups by month and restricts to none. Reporting it
    would refuse a question the database answers correctly."""
    from src.sql.date_filter import invented_period_in

    grouped = (
        "SELECT strftime('%Y-%m', StartDate) AS Month, COUNT(*) FROM TaskGroups "
        "GROUP BY Month ORDER BY 2 DESC LIMIT 1"
    )
    assert invented_period_in(grouped, "which month was my busiest") is None


def test_a_deadline_comparison_is_not_an_invented_period():
    """Overdue compares EndDate against today and names no period. It must stay."""
    from src.sql.date_filter import invented_period_in

    overdue = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.EndDate < '2026-08-29'"
    assert invented_period_in(overdue, "how many of my tasks are overdue") is None
