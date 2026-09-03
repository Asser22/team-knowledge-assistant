"""A year written as a function on the column, rewritten as the range it means.

The count is the same either way, which is why this went unnoticed. What changes is
whether an index can be used, whether the statement runs on the database this connects
to in production, and whether the criteria line can name the boundary.
"""

from __future__ import annotations

import pytest

from src.sql import year_bounds


class TestYearAsARangeCase:
    @pytest.mark.parametrize(
        "written",
        [
            "strftime('%Y', StartDate) = '2019'",
            "strftime('%Y', StartDate) = 2019",
            "CAST(strftime('%Y', StartDate) AS INTEGER) = 2019",
            "YEAR(StartDate) = 2019",
            "EXTRACT(YEAR FROM StartDate) = 2019",
        ],
    )
    def test_every_dialect_becomes_the_same_range(self, written):
        rewritten, note = year_bounds.as_a_range(f"SELECT COUNT(*) FROM t WHERE {written}")

        assert "StartDate >= '2019-01-01'" in rewritten
        assert "StartDate < '2020-01-01'" in rewritten
        assert "strftime" not in rewritten and "YEAR(" not in rewritten
        assert note is not None

    def test_the_range_is_half_open_rather_than_between(self):
        # BETWEEN '2019-01-01' AND '2019-12-31' silently drops anything timestamped
        # after midnight on the last day of the year.
        rewritten, _ = year_bounds.as_a_range("WHERE YEAR(StartDate) = 2019")

        assert "BETWEEN" not in rewritten.upper()
        assert "< '2020-01-01'" in rewritten

    def test_a_qualified_column_keeps_its_table(self):
        rewritten, _ = year_bounds.as_a_range("WHERE strftime('%Y', TaskGroups.StartDate) = '2019'")

        assert "TaskGroups.StartDate >= '2019-01-01'" in rewritten
        assert "TaskGroups.StartDate < '2020-01-01'" in rewritten

    def test_a_month_becomes_that_month_alone(self):
        rewritten, note = year_bounds.as_a_range("WHERE strftime('%Y-%m', StartDate) = '2019-03'")

        assert "StartDate >= '2019-03-01'" in rewritten
        assert "StartDate < '2019-04-01'" in rewritten
        assert note is not None

    def test_december_rolls_into_the_following_year(self):
        rewritten, _ = year_bounds.as_a_range("WHERE strftime('%Y-%m', StartDate) = '2019-12'")

        assert "StartDate < '2020-01-01'" in rewritten

    def test_several_extractions_in_one_query_are_all_rewritten(self):
        rewritten, note = year_bounds.as_a_range(
            "WHERE YEAR(StartDate) = 2019 OR YEAR(TaskStateDate) = 2021"
        )

        assert "StartDate >= '2019-01-01'" in rewritten
        assert "TaskStateDate >= '2021-01-01'" in rewritten
        assert "2019" in note and "2021" in note


class TestWhatIsLeftAloneCase:
    """A wrong rewrite answers a different question, which is worse than none."""

    @pytest.mark.parametrize(
        "written",
        [
            "strftime('%Y', StartDate) > '2019'",
            "strftime('%Y', StartDate) < '2019'",
            "strftime('%Y', StartDate) >= '2019'",
            "strftime('%Y', StartDate) IN ('2019', '2020')",
            "strftime('%Y', StartDate) LIKE '201%'",
            "strftime('%Y', StartDate) != '2019'",
        ],
    )
    def test_anything_other_than_equality_is_untouched(self, written):
        sql = f"SELECT COUNT(*) FROM t WHERE {written}"

        rewritten, note = year_bounds.as_a_range(sql)

        assert rewritten == sql
        assert note is None

    def test_a_month_outside_the_calendar_is_not_a_month(self):
        sql = "WHERE strftime('%Y-%m', StartDate) = '2019-13'"

        rewritten, note = year_bounds.as_a_range(sql)

        assert rewritten == sql
        assert note is None

    def test_a_comparison_against_another_column_is_structural(self):
        sql = "WHERE strftime('%Y', StartDate) = strftime('%Y', EndDate)"

        rewritten, note = year_bounds.as_a_range(sql)

        assert rewritten == sql
        assert note is None

    def test_a_range_already_written_over_the_column_is_unchanged(self):
        sql = "WHERE StartDate >= '2019-01-01' AND StartDate < '2020-01-01'"

        rewritten, note = year_bounds.as_a_range(sql)

        assert rewritten == sql
        assert note is None

    def test_a_query_with_no_dates_is_unchanged(self):
        sql = "SELECT COUNT(DISTINCT Id) FROM TaskGroups WHERE AssigneeId = :permitted_user_id"

        rewritten, note = year_bounds.as_a_range(sql)

        assert rewritten == sql
        assert note is None


class TestItIsInTheChainCase:
    def test_the_correction_runs_before_the_date_corrections(self):
        # It normalises the shape the date corrections and the criteria describer both
        # read, so it has to come first or they see a filter they cannot recognise.
        from src.sql import counting

        names = [correction.name for correction in counting._CORRECTIONS]

        assert names.index("year as a range") < names.index("date range not asked for")
        assert names.index("year as a range") < names.index("relative period")
