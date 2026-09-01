"""Unit tests for date parsing, Appendix F.2."""

from __future__ import annotations

from datetime import date

import pytest

from src.search import dates

TODAY = date(2026, 8, 12)  # a Wednesday in Q3


def parse(question: str):
    return dates.parse_time_expression(question, today=TODAY)


def test_last_month_produces_the_previous_calendar_month():
    result = parse("how many tasks did we close last month?")
    assert result is not None
    assert result.start.date() == date(2026, 7, 1)
    assert result.end.date() == date(2026, 7, 31)


def test_in_march_produces_march_of_the_most_recent_occurrence():
    result = parse("what happened on the Cairo onboarding task in March?")
    assert result is not None
    assert result.start.date() == date(2026, 3, 1)
    assert result.end.date() == date(2026, 3, 31)


def test_month_later_in_the_year_than_today_resolves_to_last_year():
    result = parse("what did we agree in November?")
    assert result is not None
    assert result.start.date() == date(2025, 11, 1)


def test_explicit_year_overrides_the_inference():
    result = parse("what happened in March 2025?")
    assert result is not None
    assert result.start.date() == date(2025, 3, 1)
    assert result.end.date() == date(2025, 3, 31)


def test_arabic_last_month_expression():
    result = parse("كام تاسك خلصنا الشهر اللي فات؟")
    assert result is not None
    assert result.start.date() == date(2026, 7, 1)
    assert result.end.date() == date(2026, 7, 31)


def test_arabic_month_name_expression():
    result = parse("إيه اللي حصل في مارس؟")
    assert result is not None
    assert result.start.date() == date(2026, 3, 1)
    assert result.end.date() == date(2026, 3, 31)


def test_arabic_this_month_expression():
    result = parse("التاسكات اللي خلصت الشهر ده")
    assert result is not None
    assert result.start.date() == date(2026, 8, 1)
    assert result.end.date() == date(2026, 8, 31)


def test_last_quarter_produces_the_previous_quarter():
    result = parse("how many tasks did we close last quarter?")
    assert result is not None
    assert result.start.date() == date(2026, 4, 1)
    assert result.end.date() == date(2026, 6, 30)


def test_arabic_last_quarter_expression():
    result = parse("كام تاسك قفلنا الربع اللي فات؟")
    assert result is not None
    assert result.start.date() == date(2026, 4, 1)
    assert result.end.date() == date(2026, 6, 30)


def test_quarter_by_number_with_year():
    result = parse("what did we deliver in Q1 2025?")
    assert result is not None
    assert result.start.date() == date(2025, 1, 1)
    assert result.end.date() == date(2025, 3, 31)


def test_last_year_expression():
    result = parse("how many tasks last year?")
    assert result is not None
    assert result.start.date() == date(2025, 1, 1)
    assert result.end.date() == date(2025, 12, 31)


def test_last_n_days_expression():
    result = parse("what changed in the last 7 days?")
    assert result is not None
    assert result.start.date() == date(2026, 8, 5)
    assert result.end.date() == TODAY


def test_yesterday_expression():
    result = parse("what happened yesterday?")
    assert result is not None
    assert result.start.date() == date(2026, 8, 11)
    assert result.end.date() == date(2026, 8, 11)


def test_arabic_yesterday_expression():
    result = parse("إيه اللي حصل امبارح؟")
    assert result is not None
    assert result.start.date() == date(2026, 8, 11)


def test_bare_year_expression():
    result = parse("what did we do in 2024?")
    assert result is not None
    assert result.start.date() == date(2024, 1, 1)
    assert result.end.date() == date(2024, 12, 31)


@pytest.mark.parametrize(
    "question",
    [
        "what did we agree with this client about the delivery date?",
        "احنا اتفقنا على إيه مع العميل؟",
        "why was the project delayed?",
        "ليه المشروع اتأخر؟",
    ],
)
def test_question_with_no_time_expression_produces_no_date_filter(question):
    assert parse(question) is None


def test_range_covers_the_whole_final_day():
    result = parse("in March")
    assert result is not None
    assert result.end.hour == 23
    assert result.end.minute == 59


# A date the database computes reads the machine's clock, and the model writes one
# despite the prompt forbidding it. Substituting the reference date for it was already
# done; substituting it for *every* modifier was still wrong, just wrong by a day
# rather than by everything. And two forms were not recognised at all.
class TestComputedDatesWorkOutToWhatTheyMeanCase:
    TODAY = date(2026, 8, 29)

    def _bound(self, sql: str) -> str:
        from src.sql.relative_dates import _replace_computed_dates

        rewritten, note = _replace_computed_dates(sql, self.TODAY)
        assert note is not None
        return rewritten.split("WHERE ")[1].strip()

    def test_tomorrow_is_tomorrow(self):
        """Equality was not among the operators matched, so "how many tasks are due
        tomorrow" kept a comparison against a date the database computed, matched
        nothing, answered 0, and did not mention a date in its criteria line."""
        assert (
            self._bound("SELECT 1 WHERE TaskGroups.EndDate = date('now', '+1 day')")
            == "TaskGroups.EndDate = '2026-08-30'"
        )

    def test_a_computed_date_wrapped_in_strftime_is_still_a_computed_date(self):
        """The form "كام تاسك خلصتها من سنتين" produced."""
        sql = "SELECT 1 WHERE t.TaskStateDate >= strftime('%Y-%m-%d', date('now', '-2 years'))"
        assert self._bound(sql) == "t.TaskStateDate >= '2024-08-29'"

    def test_start_of_year_is_the_first_of_january(self):
        sql = "SELECT 1 WHERE TaskGroups.StartDate >= date('now', 'start of year')"
        assert self._bound(sql) == "TaskGroups.StartDate >= '2026-01-01'"

    def test_a_month_back_from_a_day_that_month_does_not_have_is_clamped(self):
        """SQLite rolls the 31st into the next month. Neither is what somebody means,
        and the clamp keeps the result inside the period that was named."""
        from src.sql.relative_dates import _shift_months

        assert _shift_months(date(2026, 3, 31), -1) == date(2026, 2, 28)
        assert _shift_months(date(2024, 3, 31), -1) == date(2024, 2, 29)

    def test_a_date_written_down_is_left_alone(self):
        from src.sql.relative_dates import _replace_computed_dates

        sql = "SELECT 1 WHERE TaskGroups.StartDate >= '2020-01-01'"
        assert _replace_computed_dates(sql, self.TODAY) == (sql, None)


# Asked which tasks were done in April 2026, the answer was 0. There are 426 raised
# that month. The query had filtered on when a task last changed state, nothing changed
# state in April, and the count was correct for the question the query asked rather
# than for the question that was put.
class TestAZeroThatDependsOnTheColumnSaysSoCase:
    def _engine(self, tmp_path):
        import sqlite3

        from sqlalchemy import create_engine

        path = tmp_path / "dates.db"
        connection = sqlite3.connect(path)
        connection.execute(
            "CREATE TABLE TaskGroups (Id INTEGER, TaskGroupCreatorId INTEGER, "
            "IsDeleted INTEGER, StartDate TEXT, EndDate TEXT)"
        )
        connection.execute(
            "CREATE TABLE Tasks (TaskGroupId INTEGER, AssigneeId INTEGER, "
            "IsDeleted INTEGER, TaskStateDate TEXT)"
        )
        # Raised in April, never changed state in April.
        connection.execute("INSERT INTO TaskGroups VALUES (1, 901, 0, '2026-04-10', '2026-04-20')")
        connection.execute("INSERT INTO Tasks VALUES (1, 901, 0, '2026-01-05')")
        connection.commit()
        return create_engine(f"sqlite:///{path}")

    def _sql(self, column):
        return (
            f"SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups "
            f"JOIN Tasks t ON t.TaskGroupId = TaskGroups.Id "
            f"WHERE {column} >= '2026-04-01' AND {column} < '2026-05-01'"
        )

    def test_a_zero_names_the_column_that_has_rows(self, tmp_path):
        from src.sql import sanity

        note = sanity.zero_that_depends_on_the_column(
            self._engine(tmp_path), self._sql("t.TaskStateDate"), "901", 0
        )
        assert note is not None
        assert "raised" in note

    def test_a_count_that_is_not_zero_is_left_alone(self, tmp_path):
        from src.sql import sanity

        assert (
            sanity.zero_that_depends_on_the_column(
                self._engine(tmp_path), self._sql("t.TaskStateDate"), "901", 7
            )
            is None
        )

    def test_a_zero_that_is_zero_on_every_column_says_nothing(self, tmp_path):
        """Silence is right when the period genuinely holds nothing."""
        from src.sql import sanity

        sql = (
            self._sql("t.TaskStateDate").replace("2026-04", "2019-04").replace("2026-05", "2019-05")
        )
        assert sanity.zero_that_depends_on_the_column(self._engine(tmp_path), sql, "901", 0) is None
