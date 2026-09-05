"""A date range written with BETWEEN, made visible to the corrections that read bounds.

Every date correction reads a bound as a column, an operator and a value. BETWEEN
writes the same range with one column and two values, so none of them could see it:
"how many tasks did I finish this year" kept `BETWEEN DATE('now','start of year') AND
DATE('now')`, which reads the machine's clock, and the criteria line said nothing about
a year because the describer reports literal comparisons and a function call is not one.
A correct count of nought then sat under a sentence saying it had counted all completed
work.
"""

from __future__ import annotations

import pytest

from src.sql.between_bounds import as_two_bounds


class TestExpandingABetweenRangeCase:
    def test_a_computed_range_becomes_two_bounds(self):
        sql = "WHERE t.TaskStateDate BETWEEN DATE('now', 'start of year') AND DATE('now')"

        out, note = as_two_bounds(sql)

        assert "t.TaskStateDate >= DATE('now', 'start of year')" in out
        assert "t.TaskStateDate <= DATE('now')" in out
        assert "BETWEEN" not in out.upper()
        assert note is not None

    def test_a_literal_range_becomes_two_bounds(self):
        out, _ = as_two_bounds("WHERE StartDate BETWEEN '2019-01-01' AND '2019-12-31'")

        assert "StartDate >= '2019-01-01'" in out
        assert "StartDate <= '2019-12-31'" in out

    def test_the_rewrite_keeps_both_ends_inclusive(self):
        # BETWEEN includes both ends. Rewriting it as anything else would change which
        # rows match, and this correction exists to make the range visible, not to
        # change it. The relative period correction narrows it afterwards.
        out, _ = as_two_bounds("WHERE StartDate BETWEEN '2019-01-01' AND '2019-12-31'")

        assert ">=" in out and "<=" in out
        assert "<'" not in out.replace("<=", "")

    def test_the_expansion_is_parenthesised(self):
        # Two conditions replacing one have to bind as one, or an OR beside them
        # captures only half the range.
        out, _ = as_two_bounds("WHERE StartDate BETWEEN '2019-01-01' AND '2019-12-31' OR Id = 1")

        assert out.strip().startswith("WHERE (StartDate >=")
        assert ") OR Id = 1" in out

    @pytest.mark.parametrize(
        "column", ["StartDate", "EndDate", "TaskStateDate", "g.StartDate", "t.TaskStateDate"]
    )
    def test_every_date_column_is_recognised(self, column):
        out, note = as_two_bounds(f"WHERE {column} BETWEEN '2019-01-01' AND '2019-12-31'")

        assert note is not None
        assert "BETWEEN" not in out.upper()


class TestWhatIsLeftAloneCase:
    def test_a_range_over_something_that_is_not_a_date_is_untouched(self):
        sql = "WHERE Priority BETWEEN 1 AND 5"

        out, note = as_two_bounds(sql)

        assert out == sql
        assert note is None

    def test_a_query_with_no_between_is_untouched(self):
        sql = "WHERE StartDate >= '2019-01-01' AND StartDate < '2020-01-01'"

        out, note = as_two_bounds(sql)

        assert out == sql
        assert note is None


class TestItRunsBeforeTheOtherDateCorrectionsCase:
    def test_the_order_lets_the_rest_of_the_chain_see_the_range(self):
        from src.sql import counting

        names = [c.name for c in counting._CORRECTIONS]
        at = names.index("between as two bounds")

        assert at < names.index("year as a range")
        assert at < names.index("date range not asked for")
        assert at < names.index("relative period")
        assert at < names.index("period reads the wrong date")
