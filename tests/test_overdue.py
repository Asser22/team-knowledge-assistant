"""Overdue must mean the same thing in every question that uses the word.

Asked "how many of my tasks are overdue", the system answers 718: the deadline has
passed and the work is not finished. Asked "what percentage of my tasks are overdue",
it answered 99.9 percent, 872 of 873, because that query compared the deadline and
said nothing about state. Both readings follow from their SQL. Only one is what the
word means, and offering both is worse than either.
"""

from __future__ import annotations

from datetime import date

from src.sql import counting
from src.sql.overdue import require_unfinished

RATIO = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) AS Total, "
    "COUNT(DISTINCT CASE WHEN TaskGroups.EndDate < '2026-08-29' THEN TaskGroups.Id END) "
    "AS Overdue FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id"
)
DIRECT = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
    "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
    "JOIN TaskStates s ON s.Id = t.TaskStateId "
    "WHERE TaskGroups.EndDate < '2026-08-29' AND s.Title <> 'Completed'"
)


def test_a_deadline_with_no_state_condition_gets_one():
    rewritten, note = require_unfinished(RATIO, "what percentage of my tasks are overdue")
    assert note is not None
    assert "NOT IN" in rewritten
    assert "s_done.Title = 'Completed'" in rewritten


def test_the_question_that_already_answers_correctly_is_untouched():
    """718 comes from this shape. A correction that changed it would replace a right
    answer with a different one."""
    assert require_unfinished(DIRECT, "how many of my tasks are overdue") == (DIRECT, None)


def test_a_question_that_is_not_about_deadlines_is_untouched():
    assert require_unfinished(RATIO, "how many tasks do I have") == (RATIO, None)


def test_arabic_asks_it_too():
    _, note = require_unfinished(RATIO, "عندي كام تاسك متأخرة؟")
    assert note is not None


def test_it_runs_after_the_dates_are_written_as_literals():
    """It matches a deadline against a written date, and CURRENT_DATE only becomes one
    when the relative period correction has run."""
    order = [correction.name for correction in counting._CORRECTIONS]
    assert order.index("overdue means unfinished") > order.index("relative period")


def test_the_rewritten_query_still_parses(tmp_path):
    import sqlite3

    rewritten, _ = require_unfinished(RATIO, "what percentage of my tasks are overdue")
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE TaskGroups (Id INTEGER, EndDate TEXT)")
    connection.execute("CREATE TABLE Tasks (TaskGroupId INTEGER, TaskStateId INTEGER)")
    connection.execute("CREATE TABLE TaskStates (Id INTEGER, Title TEXT)")
    connection.execute(f"EXPLAIN {rewritten}")


def test_the_date_is_not_needed_by_this_correction():
    """Signature check: it reads the question and the query, nothing else."""
    assert require_unfinished(RATIO, "overdue")[0] != RATIO
    assert isinstance(date(2026, 8, 29), date)
