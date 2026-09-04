"""Counting path executed against a real database, Appendix F.4.

The permission scoping tests here are blocking: a count that includes another
person's records is a privacy failure, not an accuracy problem.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from src.sql import counting, scope
from tests.fixtures.build_test_db import build_test_db


@pytest.fixture
def engine(fixture_paths):
    tasks_path, _ = fixture_paths
    return build_test_db(tasks_path=tasks_path)


def run(engine, sql: str, user_id: str, question: str = "test question"):
    """Run a pre-written query through the same safety and scoping path as generated SQL.

    The question matters even when the SQL is supplied. The corrections read it to
    decide whether each condition in the query was asked for, so a query about a state
    handed over with a question that mentions none has its state condition removed, as
    it should be. Tests that supply SQL should supply a question that matches it.
    """
    return counting.answer_counting_question(engine, question, user_id, generated_sql=sql)


def test_a_count_executed_as_user_a_never_includes_records_belonging_only_to_user_b(
    engine, user_a, user_b
):
    everything = (
        engine.connect()
        .execute(text("SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"))
        .scalar()
    )

    as_alice = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", user_a)
    as_bassem = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", user_b)

    assert as_alice.succeeded and as_bassem.succeeded
    assert as_alice.single_number == 10
    assert as_bassem.single_number == 10
    # Neither person sees the whole company; the two sets are disjoint and complete.
    assert as_alice.single_number + as_bassem.single_number == everything


def test_counts_respect_permissions_with_additional_conditions(engine, user_a, user_b):
    completed = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id "
        "JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'"
    )
    asked = "how many tasks are completed"
    as_alice = run(engine, completed, user_a, asked)
    as_bassem = run(engine, completed, user_b, asked)

    assert as_alice.single_number == 5  # T-1001, 1002, 1004, 1006, 1009
    assert as_bassem.single_number == 4  # T-2001, 2004, 2006, 2009


def test_a_person_assigned_but_not_creator_sees_those_tasks(engine, user_c):
    """user_carla creates nothing; she is only ever an assignee, on both people's tasks."""
    result = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", user_c)
    assert result.succeeded
    assert result.single_number == 7


def test_a_user_with_no_tasks_sees_zero_not_everything(engine):
    result = run(engine, "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups", "user_nobody")
    assert result.succeeded
    assert result.single_number == 0


def test_the_permission_condition_is_present_in_every_executed_query(engine, user_a):
    result = run(
        engine,
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.Title LIKE '%Cairo%'",
        user_a,
    )

    assert result.sql_executed is not None
    assert scope.has_permission_condition(result.sql_executed)


def test_attempting_a_write_query_is_rejected(engine, user_a):
    result = run(engine, "DELETE FROM TaskGroups", user_a)

    assert not result.succeeded
    assert result.sql_executed is None
    assert "SELECT" in (result.rejected_reason or "")

    # The data is untouched.
    remaining = (
        engine.connect()
        .execute(text("SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"))
        .scalar()
    )
    assert remaining == 20


def test_a_query_referencing_a_table_outside_the_allow_list_is_rejected(engine, user_a):
    result = run(engine, "SELECT * FROM salaries", user_a)
    assert not result.succeeded
    assert "allow list" in (result.rejected_reason or "")


def test_a_join_within_the_allow_list_runs_and_stays_scoped(engine, user_a):
    result = run(
        engine,
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id",
        user_a,
    )
    assert result.succeeded
    assert scope.has_permission_condition(result.sql_executed or "")
    # Alice's 10 tasks with their assignee rows, never another person's tasks.
    assert (result.single_number or 0) > 0


def test_row_limit_is_applied_to_the_executed_query(engine, user_a):
    result = run(engine, "SELECT TaskGroups.Id, TaskGroups.Title FROM TaskGroups", user_a)
    assert result.succeeded
    assert "LIMIT" in (result.sql_executed or "")


def test_criteria_are_reported_so_the_number_can_be_checked(engine, user_a):
    result = run(
        engine,
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId=TaskGroups.Id "
        "JOIN TaskStates s ON s.Id=t.TaskStateId WHERE s.Title='Completed'",
        user_a,
        "how many tasks are completed",
    )
    assert result.succeeded
    assert "Completed" in result.criteria


def test_listing_tasks_returns_rows_only_from_permitted_tasks(engine, user_a, user_b):
    result = run(engine, "SELECT TaskGroups.Id FROM TaskGroups", user_a)
    returned = {str(row["Id"]) for row in result.rows}

    assert returned
    assert all(task_id.startswith("T-1") for task_id in returned)
    assert not any(task_id.startswith("T-2") for task_id in returned)


def test_invalid_sql_from_the_model_is_a_rejection_not_a_crash():
    """Gemma wrote "AND LIKE '%البنوك%'" with no column in front of it. The request
    failed outright instead of falling back to the records, so a question the data
    could have answered another way returned an error.

    A model writing invalid SQL is ordinary. It must leave the count unavailable,
    not end the request.
    """
    engine = build_test_db()

    result = counting.answer_counting_question(
        engine,
        "how many bank tasks in May?",
        "user_alice",
        generated_sql="SELECT COUNT(*) FROM TaskGroups WHERE LIKE '%bank%'",
    )

    assert not result.succeeded
    assert result.rejected_reason and "could not run" in result.rejected_reason
    assert result.single_number is None, "an unrunnable query must not report a number"


def test_a_query_naming_a_column_that_does_not_exist_is_a_rejection_not_a_crash():
    engine = build_test_db()

    result = counting.answer_counting_question(
        engine,
        "how many?",
        "user_alice",
        generated_sql="SELECT COUNT(*) FROM TaskGroups WHERE NoSuchColumn = 1",
    )

    assert not result.succeeded
    assert result.single_number is None


def test_the_criteria_shown_do_not_contain_the_permission_internals():
    """The sentence beside the number is for the person asking, not for us.

    Taken from the scoped query, it read: "Counted using:
    (TaskGroups.TaskGroupCreatorId = :permitted_user_id OR TaskGroups.Id IN (SELECT
    TaskGroupId FROM Tasks WHERE AssigneeId = :permitted_user_id ...". That is our
    permission filter, which is always applied and which they cannot act on.
    """
    engine = build_test_db()

    result = counting.answer_counting_question(
        engine,
        "how many tasks did we complete?",
        "user_alice",
        generated_sql=(
            "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
            "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
            "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed'"
        ),
    )

    assert result.succeeded
    assert result.criteria
    for internal in (":permitted_user_id", "TaskGroupCreatorId", "AssigneeId", "SELECT"):
        assert internal not in result.criteria, f"{internal!r} leaked into what the user sees"
    # It should still say what was counted.
    assert "Completed" in result.criteria


# ------------------------------------------------------- what the number counted

# The criteria line is the only thing standing between a number and a person who
# cannot check it. Both halves have been missing at different times: first the
# permission scope, then the question's own conditions.

SCOPED = (
    "SELECT COUNT(DISTINCT TaskGroups.Id) FROM (SELECT * FROM TaskGroups WHERE "
    "((TaskGroups.TaskGroupCreatorId = :permitted_user_id OR TaskGroups.Id IN "
    "(SELECT TaskGroupId FROM Tasks WHERE AssigneeId = :permitted_user_id))) ) "
    "AS TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id"
)


def test_criteria_names_the_questions_own_assignee_condition():
    draft = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "WHERE t.AssigneeId = :permitted_user_id AND (t.IsDeleted = 0)"
    )
    described = counting.describe_criteria("how many are assigned to me", draft, SCOPED)
    assert "assigned to you" in described
    assert "you can see" in described


def test_criteria_separates_completed_by_me_from_completed_anywhere():
    mine = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId "
        "WHERE t.AssigneeId = :permitted_user_id AND s.Title = 'Completed'"
    )
    anywhere = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed'"
    )
    a = counting.describe_criteria("how many have I completed", mine, SCOPED)
    b = counting.describe_criteria("how many tasks are completed", anywhere, SCOPED)
    assert a != b, "two different counts must not print the same criteria"
    assert "tasks assigned to you" in a
    assert "tasks assigned to you" not in b
    assert "with state Completed" in a and "with state Completed" in b


def test_criteria_reports_a_date_range():
    draft = (
        "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.StartDate >= '2025-01-01' "
        "AND TaskGroups.StartDate < '2026-01-01'"
    )
    described = counting.describe_criteria("how many in 2025", draft, SCOPED)
    assert "starting between 2025-01-01 and 2026-01-01" in described


# The criteria line is complete by construction or it is worthless. Three versions of
# it were assembled from conditions the code knew how to phrase and said nothing about
# the rest, so it could always be wrong in the one direction that matters and never
# look wrong. The last of those returned 718 for "how many assigned to me are not
# completed", which is exactly right, and described it as "tasks assigned to you",
# which is exactly the count of 873.


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("s.Title = 'Completed'", "with state Completed"),
        ("s.Title <> 'Completed'", "with state other than Completed"),
        ("s.Title != 'Completed'", "with state other than Completed"),
        ("t.Percentage > 50", "progress more than 50"),
        ("t.Percentage >= 50", "progress at least 50"),
        ("TaskGroups.EndDate < '2025-01-01'", "due before 2025-01-01"),
    ],
)
def test_every_operator_the_model_writes_is_described(condition, expected):
    sql = f"SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id JOIN TaskStates s ON s.Id = t.TaskStateId WHERE {condition}"
    assert expected in counting.describe_criteria("q", sql, SCOPED)


@pytest.mark.parametrize(
    "condition",
    [
        "t.SeenState = 1",
        "t.Rate >= 4",
        "TaskGroups.Priority > 2",
        "t.EstimatedTime <= 8",
        "TaskGroups.Title LIKE '%backup%'",
    ],
)
def test_a_condition_with_no_phrasing_is_shown_rather_than_dropped(condition):
    """Uglier than a phrase, and the only alternative to being silently wrong.

    Checked by comparing against the same query without the condition, rather than by
    looking for a word. What has to hold is that adding a condition changes the
    sentence, whatever wording it ends up with; asserting a particular word would
    pass just as well on a description that named the condition and got it backwards.
    """
    base = "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id"
    without = counting.describe_criteria("q", base, SCOPED)
    with_it = counting.describe_criteria("q", f"{base} WHERE {condition}", SCOPED)

    assert with_it != without, (
        f"{condition!r} applied to the count and the description never mentioned it"
    )
    value = condition.split()[-1].strip("'%")
    assert value in with_it, f"the description does not say what {condition!r} compared against"


def test_the_exact_pair_that_printed_the_same_criteria_for_different_numbers():
    """718 and 873 are both correct and they are not the same question."""
    base = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId "
        "WHERE t.AssigneeId = :permitted_user_id"
    )
    assigned = counting.describe_criteria("how many assigned to me", base, SCOPED)
    not_done = counting.describe_criteria(
        "how many assigned to me are not completed",
        base + " AND s.Title != 'Completed'",
        SCOPED,
    )
    assert assigned != not_done
    assert "other than Completed" in not_done
    assert "other than Completed" not in assigned


def test_join_conditions_are_not_reported_as_filters():
    """Nobody asked for TaskGroupId = TaskGroupId, and saying so buries what they did ask."""
    sql = (
        "SELECT COUNT(*) FROM TaskGroups JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
        "JOIN TaskStates s ON s.Id = t.TaskStateId WHERE s.Title = 'Completed'"
    )
    described = counting.describe_criteria("q", sql, SCOPED)
    assert "TaskGroupId" not in described
    assert "with state Completed" in described


# --------------------------------- a database that cannot be opened is not a finding

# Both arrive here as a DatabaseError: a query that is wrong, and a database that
# cannot be reached. Treating them alike sent a counting question to the search path,
# which reported that the records do not contain the number. An unreachable database
# has no bearing on what the records contain.


@pytest.mark.parametrize(
    "message",
    [
        "unable to open database file",
        "connection refused",
        "server closed the connection unexpectedly",
        "login failed for user",
    ],
)
def test_these_mean_the_database_could_not_be_reached(message):
    assert counting._is_unreachable(Exception(message))


@pytest.mark.parametrize(
    "message",
    [
        "no such table: TaskGroups",
        'near "AND": syntax error',
        "no such column: Foo",
        "ambiguous column name: Title",
    ],
)
def test_these_mean_the_query_was_wrong(message):
    """These must still fall through to search, which is the deliberate behaviour."""
    assert not counting._is_unreachable(Exception(message))


def test_an_unreachable_database_is_answered_rather_than_fallen_back_from(tmp_path):
    engine = create_engine("sqlite:////nowhere/at/all/missing.db")
    result = counting.answer_counting_question(
        engine,
        "how many tasks are assigned to me",
        "901",
        generated_sql="SELECT COUNT(*) FROM TaskGroups",
    )
    assert not result.succeeded
    assert result.refusal_message is not None
    assert "could not be reached" in result.refusal_message
    lowered = result.refusal_message.lower()
    for claim in ("do not contain", "nothing in the tasks", "you have no"):
        assert claim not in lowered


# --------------------------------------- a stray token in front of a valid statement

# The model occasionally emits one junk token before the SQL. Asked the same question
# three times it produced the same correct query twice and "ibas SELECT COUNT(...)"
# once, and that third run was refused, because the check for whether the model wrote
# SQL at all requires the text to start with a keyword. A question that answers
# correctly two times in three is worse than one that always fails: the failure looks
# like the data rather than like a defect.
#
# The distinction that has to hold: a stray token is a decoding slip and the statement
# should run; a sentence in front of a statement is the model declining to answer, and
# that has to keep being refused.

RUNS = [
    "ibas SELECT COUNT(*) FROM TaskGroups",
    "SELECT COUNT(*) FROM TaskGroups",
    "   \n  SELECT COUNT(*) FROM TaskGroups",
    "xy SELECT COUNT(*) FROM TaskGroups",
    "```\nSELECT COUNT(*) FROM TaskGroups",
]

REFUSED = [
    "This is a trick question. The database schema does not contain any salary "
    "information.\n\nSQL: SELECT NULL",
    "The records do not have that. SELECT NULL",
    "I cannot answer this because the schema has no such column at all SELECT 1",
    "No SQL here at all",
    "",
]


@pytest.mark.parametrize("raw", RUNS)
def test_a_stray_token_does_not_stop_a_valid_statement(raw):
    assert counting._looks_like_a_query(counting._trim_leading_noise(raw))


@pytest.mark.parametrize("raw", REFUSED)
def test_the_model_declining_is_still_a_refusal(raw):
    assert not counting._looks_like_a_query(counting._trim_leading_noise(raw))


def test_the_statement_itself_is_not_altered():
    """Only what sits in front of it comes off."""
    statement = "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE IsDeleted = 0"
    assert counting._trim_leading_noise(f"ibas {statement}") == statement


# ------------------------------------------------- the corrections, as a contract

# Twelve rewrites run on every generated query, and the order among them matters:
# three separate faults have come from one running before or after another. These
# assert the properties the chain relies on rather than re-testing each correction,
# which its own module does.


def test_every_correction_is_named_for_the_log():
    """A rewritten query nobody can attribute is worse than one nobody rewrote."""
    for correction in counting._CORRECTIONS:
        assert correction.name
        assert correction.name == correction.name.lower(), "names read as prose in the log"


def test_the_names_are_distinct():
    names = [correction.name for correction in counting._CORRECTIONS]
    assert len(names) == len(set(names))


def test_the_order_the_faults_were_traced_to_is_the_order_here():
    """Each pair below is one that produced a wrong answer when reversed."""
    order = [correction.name for correction in counting._CORRECTIONS]

    # A statement that does not parse cannot be read by anything after it.
    assert order.index("missing keyword") == 0
    # A rule looking for AssigneeId does not recognise AssignedTo.
    assert order.index("column name") < order.index("identity not asked for")
    # A misspelled function fails the statement the same way a misspelled column does,
    # so it is repaired alongside it and before anything reads the query.
    assert order.index("function name") < order.index("identity not asked for")
    # Substituting first turned a literal into the parameter, which removal then
    # stripped: 7,890 instead of 155.
    assert order.index("own identifier") > order.index("identity not asked for")
    # A misspelled state matches nothing, so spelling is settled before the condition
    # is judged.
    assert order.index("state spelling") < order.index("state not asked for")
    # An invented range is removed before a real one is corrected, so the correction
    # is never applied to a range that should not be there.
    assert order.index("date range not asked for") < order.index("relative period")
    # Shape last, once the conditions are final.
    assert order.index("unnecessary join") > order.index("state not asked for")


def test_a_correction_leaves_an_ordinary_query_alone(engine, user_a):
    """Every one of them must be a no-op on a query that is already right."""
    good = (
        "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
        "WHERE TaskGroups.TaskGroupCreatorId = :permitted_user_id "
        "AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
    )
    from datetime import date as _date

    for correction in counting._CORRECTIONS:
        rewritten, note = correction.apply(
            good, "how many tasks i created", _date(2026, 8, 28), user_a
        )
        assert rewritten == good, f"{correction.name} changed a query that was already right"
        assert note is None


# Counts printed with a criteria line naming no condition at all. The number was real
# and there was nothing beside it saying what had been counted, which is the one thing
# this system asks people to read before believing a figure.
class TestEveryConditionReachesTheCriteriaLineCase:
    def test_a_column_holding_nothing_is_described(self):
        """ "How many of my tasks have no due date" is `EndDate IS NULL`, and IS NULL was
        skipped as plumbing on every column, which it is only on the deleted-row ones."""
        described, _ = counting._describe_conditions("WHERE TaskGroups.EndDate IS NULL")
        assert described == ["with no due date"]

    def test_the_deleted_row_plumbing_is_still_left_out(self):
        described, _ = counting._describe_conditions(
            "WHERE (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)"
        )
        assert described == []

    def test_a_column_required_to_hold_something_reads_the_other_way(self):
        described, _ = counting._describe_conditions("WHERE TaskGroups.EndDate IS NOT NULL")
        assert described == ["with a due date"]

    def test_a_date_part_compared_inside_a_call_is_described(self):
        """ "How many tasks started at midnight" is `strftime('%H:%M', StartDate) =
        '00:00'`. The comparison pattern cannot see it, because the column sits inside
        a call rather than beside the operator: sixteen tasks counted, nothing said."""
        described, _ = counting._describe_conditions(
            "WHERE strftime('%H:%M', TaskGroups.StartDate) = '00:00'"
        )
        assert described == ["starting where the time is 00:00"]

    def test_a_month_pulled_out_and_compared_is_described(self):
        described, _ = counting._describe_conditions(
            "WHERE strftime('%Y-%m', t.TaskStateDate) = '2023-01'"
        )
        assert described == ["last changed where the month is 2023-01"]


# Two different columns are called Title. TaskStates.Title holds the state,
# TaskGroups.Title holds the task's name, and describing both as a state was wrong in
# a way that looked like an answer: asked which month a broadcast happened in, the
# query matched the topic against the task name, found nothing, and the criteria line
# read "tasks with state broadcast بتاع نون", naming a state nothing has.
class TestATitleIsNotAStateCase:
    def test_a_task_name_is_described_as_a_name(self):
        described, _ = counting._describe_conditions("WHERE TaskGroups.Title = 'a topic'")
        assert described == ["named exactly a topic"]

    def test_a_state_is_still_described_as_a_state(self):
        described, _ = counting._describe_conditions("WHERE s.Title = 'Completed'")
        assert described == ["with state Completed"]

    def test_an_unqualified_title_is_read_as_a_state(self):
        """The states table is the one queries usually mean, and every worked example
        writes it as s.Title, so an unqualified Title is far more likely to be one."""
        described, _ = counting._describe_conditions("WHERE Title = 'Completed'")
        assert described == ["with state Completed"]


# The model occasionally answers in prose where a query was asked for, and asking again
# almost always produces one. A consistency run caught this once on a question that
# answered correctly on the next three attempts, from the same text and the same
# reference date.
class TestOneRetryWhenNoQueryComesBackCase:
    def test_a_caller_supplying_the_query_gets_it_back_unchanged(self, engine, user_a):
        """A caller testing an exact statement must not have it regenerated underneath
        them, which is the whole point of being able to pass one in."""
        prose = "This is a trick question."
        result = counting.answer_counting_question(
            engine, "how many tasks do I have", user_a, generated_sql=prose
        )
        assert result.sql_generated == prose
        assert result.rows == []

    def test_the_retry_only_fires_on_prose(self, monkeypatch, engine, user_a):
        """A query that parses must be used as written, with no second call."""
        calls = []
        good = "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"

        def once(question, today=None):
            calls.append(question)
            return good

        monkeypatch.setattr(counting, "generate_sql", once)
        counting.answer_counting_question(engine, "how many tasks do I have", user_a)
        assert len(calls) == 1

    def test_prose_is_asked_again_and_the_second_answer_is_used(self, monkeypatch, engine, user_a):
        answers = ["I cannot answer that.", "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"]

        def twice(question, today=None):
            return answers.pop(0)

        monkeypatch.setattr(counting, "generate_sql", twice)
        result = counting.answer_counting_question(engine, "how many tasks do I have", user_a)
        assert not answers, "the second attempt was never made"
        assert result.sql_generated.startswith("SELECT")


# The rows offered as evidence under a count, and the order they come back in.
#
# Without an order the database returns whichever rows it reaches first, which is the
# oldest. "How many tasks are assigned to me" and "how many of those are completed"
# then illustrated themselves with the same five tasks from 2019: both lists correct,
# and the pair reading as though the second question had been ignored.


class TestTheExamplesUnderACountCase:
    def test_the_examples_are_the_most_recent_work(self):
        from src.sql.counting import _as_row_query

        rewritten = _as_row_query(
            "SELECT COUNT(DISTINCT TaskGroups.Id) FROM (SELECT * FROM TaskGroups) AS TaskGroups "
            "JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id LIMIT 1000"
        )

        assert "ORDER BY TaskGroups.StartDate DESC" in rewritten

    def test_the_row_limit_survives_the_ordering(self):
        from src.sql.counting import _EXAMPLE_ROWS, _as_row_query

        rewritten = _as_row_query(
            "SELECT COUNT(DISTINCT TaskGroups.Id) FROM (SELECT * FROM TaskGroups) AS TaskGroups"
        )

        assert rewritten.rstrip().endswith(f"LIMIT {_EXAMPLE_ROWS}")
        assert rewritten.count("LIMIT") == 1

    def test_a_grouped_query_still_offers_no_examples(self):
        # A count broken down by something is several counts, and one list of rows
        # cannot illustrate them.
        from src.sql.counting import _as_row_query

        assert _as_row_query("SELECT COUNT(*) FROM TaskGroups GROUP BY TaskGroupCreatorId") is None
