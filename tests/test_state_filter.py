"""Removing a state condition the question never asked for.

The third of the same family, after the invented identity condition and the invented
date range: the model narrows a question and answers the narrower one, and nothing in
the number says it did.

Asked "what was my last task title", the model wrote `s.Title = 'Completed'` and
returned the last task the person *finished*. Their last task might be one they have
not started, and the answer looked exactly as confident either way.
"""

from __future__ import annotations

import pytest

from src.sql.state_filter import drop_unrequested_state_filter, names_a_state

LAST_TASK = (
    "SELECT TaskGroups.Title, TaskGroups.StartDate FROM TaskGroups "
    "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
    "JOIN TaskStates s ON s.Id = t.TaskStateId "
    "WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed' "
    "AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) "
    "ORDER BY TaskGroups.StartDate DESC LIMIT 1"
)

NAMES_A_STATE = [
    # Obligation names a state without naming a state name. Leaving these out stripped
    # the not-completed condition and turned 718 into 873, the count of everything
    # assigned whatever its state. Caught by the regression suite, not by a unit test.
    "how many tasks do I have to do",
    "how many do I still have to do",
    "how many are left",
    "كام تاسك لسه عليا",
    "how many tasks have I completed",
    "how many are still open",
    "how many were rejected",
    "how many tasks are in progress",
    "how many tasks are not completed",
    "what is the status of task 123",
    "list my new tasks",
    "عندي كام مهمه متأخره",
    "ايه التاسكات اللي خلصتها",
]

NAMES_NO_STATE = [
    "what was my last task title",
    "how many tasks are assigned to me",
    "how many tasks do I have",
    "what is the title of task 2753",
    "how many tasks did i create",
    # "Started" reads as a state and is far more often temporal. Treating it as one
    # left an invented state condition in place on every question about a period.
    "how many tasks started in 2021",
    "ايه اخر تاسك ليا",
]


@pytest.mark.parametrize("question", NAMES_A_STATE)
def test_these_questions_ask_about_a_state(question):
    assert names_a_state(question)


@pytest.mark.parametrize("question", NAMES_NO_STATE)
def test_these_questions_do_not(question):
    assert not names_a_state(question)


def test_an_invented_state_condition_is_removed():
    rewritten, note = drop_unrequested_state_filter(LAST_TASK, "what was my last task title")
    assert "s.Title = 'Completed'" not in rewritten
    assert note is not None


def test_everything_the_question_did_ask_for_survives():
    rewritten, _ = drop_unrequested_state_filter(LAST_TASK, "what was my last task title")
    assert "t.AssigneeId = :permitted_user_id" in rewritten
    assert "ORDER BY TaskGroups.StartDate DESC" in rewritten
    assert "LIMIT 1" in rewritten
    assert "IsDeleted" in rewritten


def test_a_state_the_question_did_ask_for_is_kept():
    kept, note = drop_unrequested_state_filter(LAST_TASK, "what was my last completed task")
    assert kept == LAST_TASK
    assert note is None


def test_a_query_with_no_state_condition_is_left_alone():
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.IsDeleted = 0"
    assert drop_unrequested_state_filter(sql, "how many tasks do I have") == (sql, None)


def test_the_tasks_own_title_is_never_mistaken_for_a_state():
    """TaskGroups.Title is the task's name. Filtering on it is searching by name."""
    sql = (
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.Title LIKE '%backup%' "
        "AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
    )
    assert drop_unrequested_state_filter(sql, "how many backup tasks do I have") == (sql, None)


def test_the_repaired_query_still_runs(tmp_path):
    """Checked against SQLite, because a query that merely looks valid is worth nothing."""
    import sqlite3

    connection = sqlite3.connect(tmp_path / "t.db")
    connection.executescript(
        "CREATE TABLE TaskGroups (Id INTEGER, Title TEXT, StartDate TEXT);"
        "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER, TaskStateId INTEGER,"
        " IsDeleted INTEGER);"
        "CREATE TABLE TaskStates (Id INTEGER, Title TEXT);"
        "INSERT INTO TaskStates VALUES (1, 'New'), (2, 'Completed');"
        "INSERT INTO TaskGroups VALUES (1, 'finished one', '2024-01-01'),"
        " (2, 'the newest one', '2025-01-01');"
        "INSERT INTO Tasks VALUES (1, 901, 2, 0), (2, 901, 1, 0);"
    )
    before = connection.execute(LAST_TASK, {"permitted_user_id": 901}).fetchall()
    widened, _ = drop_unrequested_state_filter(LAST_TASK, "what was my last task title")
    after = connection.execute(widened, {"permitted_user_id": 901}).fetchall()
    connection.close()

    assert before == [("finished one", "2024-01-01")], "the state condition hides the newer task"
    assert after == [("the newest one", "2025-01-01")]
