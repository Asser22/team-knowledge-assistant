"""Working out what "last year" means, rather than asking the model to.

The reference date is given to the model so relative time can be resolved, and the
prompt says a relative period is a whole calendar period. The model still got it
wrong, and quietly. Asked for last year against a reference date in August 2026 it
wrote August 2024 to August 2025, which is not any year; told to use calendar years it
wrote 2024 to 2025, which is the wrong one. Both returned zero, and zero was also the
right answer for 2025, so nothing in the output separated a right answer from a wrong
query.

This is arithmetic on a date. It is computed here and tested.
"""

from __future__ import annotations

from datetime import date

import pytest

from src.sql.relative_dates import correct_relative_range, resolve

# A Wednesday, deliberately mid-month and mid-year so every boundary is visible.
TODAY = date(2026, 8, 26)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("last year", (date(2025, 1, 1), date(2026, 1, 1))),
        ("this year", (date(2026, 1, 1), date(2027, 1, 1))),
        ("last month", (date(2026, 7, 1), date(2026, 8, 1))),
        ("this month", (date(2026, 8, 1), date(2026, 9, 1))),
        ("last week", (date(2026, 8, 17), date(2026, 8, 24))),
        ("today", (date(2026, 8, 26), date(2026, 8, 27))),
        ("yesterday", (date(2026, 8, 25), date(2026, 8, 26))),
        # Both Arabic spellings of each, since the normalisation runs first.
        ("السنة اللي فاتت", (date(2025, 1, 1), date(2026, 1, 1))),
        ("السنه اللى فاتت", (date(2025, 1, 1), date(2026, 1, 1))),
        ("الشهر ده", (date(2026, 8, 1), date(2026, 9, 1))),
        ("النهاردة", (date(2026, 8, 26), date(2026, 8, 27))),
    ],
)
def test_a_relative_period_resolves_to_the_calendar_period(question, expected):
    assert resolve(f"how many tasks {question}", TODAY) == expected


@pytest.mark.parametrize(
    "question",
    ["how many tasks in 2019", "how many tasks are assigned to me", "what is my last task"],
)
def test_a_question_naming_no_relative_period_resolves_to_nothing(question):
    assert resolve(question, TODAY) is None


def test_january_rolls_the_month_back_into_the_previous_year():
    assert resolve("last month", date(2026, 1, 15)) == (date(2025, 12, 1), date(2026, 1, 1))


def test_a_leap_february_ends_on_the_29th():
    start, end = resolve("this month", date(2024, 2, 10))
    assert (start, end) == (date(2024, 2, 1), date(2024, 3, 1))


SQL = (
    "SELECT COUNT(*) FROM TaskGroups g WHERE g.StartDate >= '2024-08-26' "
    "AND g.StartDate < '2025-08-26' AND g.IsDeleted = 0"
)


def test_the_model_s_range_is_replaced_with_the_right_one():
    """The exact failure: a rolling window where a calendar year was meant."""
    rewritten, note = correct_relative_range(SQL, "what did I complete last year", TODAY)
    assert "'2025-01-01'" in rewritten
    assert "'2026-01-01'" in rewritten
    assert "2024-08-26" not in rewritten
    assert note is not None


def test_everything_else_in_the_query_survives():
    rewritten, _ = correct_relative_range(SQL, "what did I complete last year", TODAY)
    assert "COUNT(*)" in rewritten
    assert "g.IsDeleted = 0" in rewritten
    assert rewritten.count("g.StartDate") == 2


def test_a_range_the_model_already_had_right_is_not_reported_as_changed():
    right = SQL.replace("2024-08-26", "2025-01-01").replace("2025-08-26", "2026-01-01")
    assert correct_relative_range(right, "what did I complete last year", TODAY) == (right, None)


def test_an_explicit_year_is_left_alone():
    """ "In 2019" is not relative to anything and must not be moved."""
    assert correct_relative_range(SQL, "how many tasks started in 2019", TODAY) == (SQL, None)


def test_a_query_with_no_dates_is_left_alone():
    sql = "SELECT COUNT(*) FROM TaskGroups g WHERE g.IsDeleted = 0"
    assert correct_relative_range(sql, "what did I complete last year", TODAY) == (sql, None)


# ------------------------------------------------ dates the database computes

# The prompt forbids CURRENT_DATE and the schema asks for literals. The model wrote
# `date('now', 'start of year')` anyway, and worse, invented a modifier: "start of next
# year" is not one SQLite has, so the expression is NULL, every comparison against it
# is NULL, and "how many tasks started this year" came back as 0 where the answer is
# 3,637. A zero from a malformed date is indistinguishable from a zero that is true.

COMPUTED = (
    "SELECT COUNT(*) FROM TaskGroups WHERE "
    "TaskGroups.StartDate >= date('now', 'start of year') AND "
    "TaskGroups.StartDate < date('now', 'start of next year')"
)


def test_a_computed_range_is_replaced_when_the_question_names_a_period():
    rewritten, note = correct_relative_range(COMPUTED, "how many tasks started this year", TODAY)
    assert "date(" not in rewritten
    assert "'2026-01-01'" in rewritten
    assert "'2027-01-01'" in rewritten
    assert note is not None


def test_a_computed_date_is_replaced_even_with_no_period_named():
    """It reads the machine's clock, which is not the date the question is asked against."""
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.EndDate < date('now')"
    rewritten, note = correct_relative_range(sql, "how many of my tasks are overdue", TODAY)
    assert "date(" not in rewritten
    assert "'2026-08-26'" in rewritten
    assert note is not None


@pytest.mark.parametrize(
    "expression", ["CURRENT_DATE", "CURRENT_TIMESTAMP", "datetime('now')", "date('now', '-1 day')"]
)
def test_every_form_of_computed_date_is_caught(expression):
    sql = f"SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.EndDate < {expression}"
    rewritten, note = correct_relative_range(sql, "what is overdue", TODAY)
    assert note is not None
    assert "CURRENT" not in rewritten.upper()
    assert "date(" not in rewritten.lower()


def test_a_literal_date_with_no_period_named_is_left_alone():
    """Only computed dates are touched here; an invented literal range is the other guard."""
    sql = "SELECT COUNT(*) FROM TaskGroups WHERE TaskGroups.StartDate >= '2019-01-01'"
    assert correct_relative_range(sql, "how many tasks are assigned to me", TODAY) == (sql, None)


# Forward periods. Every deadline question is about one, and none of them was
# recognised: asked what was due next month against a reference date in September, the
# model's own range stood and the answer covered September. "Next month" returned this
# month's work, and the criteria line agreed with the query rather than the question.


class TestPeriodsAheadOfTheReferenceDateCase:
    REFERENCE = date(2026, 9, 5)

    @pytest.mark.parametrize(
        "question,start,end",
        [
            ("how many tasks are due next month?", date(2026, 10, 1), date(2026, 11, 1)),
            ("what is due next week?", date(2026, 9, 7), date(2026, 9, 14)),
            ("what is due tomorrow?", date(2026, 9, 6), date(2026, 9, 7)),
            ("what is due next year?", date(2027, 1, 1), date(2028, 1, 1)),
        ],
    )
    def test_a_period_ahead_resolves_to_that_period(self, question, start, end):
        assert resolve(question, self.REFERENCE) == (start, end)

    @pytest.mark.parametrize(
        "question,start",
        [
            ("ايه المطلوب الشهر الجاي؟", date(2026, 10, 1)),
            ("ايه المطلوب الاسبوع الجاي؟", date(2026, 9, 7)),
            ("ايه المطلوب بكره؟", date(2026, 9, 6)),
        ],
    )
    def test_the_same_periods_in_arabic(self, question, start):
        resolved = resolve(question, self.REFERENCE)

        assert resolved is not None
        assert resolved[0] == start

    def test_next_month_does_not_shadow_this_month(self):
        # Both patterns are in one table read in order, so the wrong one matching first
        # would answer every forward question with the current period.
        assert resolve("this month", self.REFERENCE)[0] == date(2026, 9, 1)
        assert resolve("next month", self.REFERENCE)[0] == date(2026, 10, 1)

    def test_next_month_rolls_over_the_year(self):
        assert resolve("next month", date(2026, 12, 20)) == (date(2027, 1, 1), date(2027, 2, 1))

    def test_next_week_is_the_whole_week_not_seven_days_from_now(self):
        # A calendar week, like every other period here. Counted forward from the day
        # instead, "next week" would start on a Saturday and end on a Friday.
        start, end = resolve("next week", self.REFERENCE)

        assert start.weekday() == 0
        assert (end - start).days == 7
