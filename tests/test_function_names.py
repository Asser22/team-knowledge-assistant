"""A SQL function the model spelled wrong.

Asked which of their tasks took the longest, the model wrote JULIARY where the
function is julianday. SQLite rejected the statement, the count was unavailable, and
the question was answered from prose instead: "the records do not contain information
about how long each task took", to somebody whose longest task is in the data.
"""

from __future__ import annotations

from src.sql.function_names import correct_function_names


def test_the_function_that_failed_is_repaired():
    sql = "SELECT CAST(JULIARY(EndDate) - JULIARY(StartDate) AS INTEGER) FROM TaskGroups"
    corrected, note = correct_function_names(sql)
    assert "JULIANDAY(EndDate)" in corrected
    assert "JULIARY" not in corrected
    assert note is not None and "JULIARY" in note


def test_a_correct_statement_is_left_exactly_as_it_was():
    sql = "SELECT strftime('%Y', StartDate), COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"
    assert correct_function_names(sql) == (sql, None)


def test_a_name_that_is_not_a_misspelling_is_left_to_fail():
    """A guess would turn a query that fails loudly into one that answers the wrong
    question, which is worse than the failure."""
    sql = "SELECT nosuchfunction(EndDate) FROM TaskGroups"
    assert correct_function_names(sql) == (sql, None)


def test_short_names_are_never_corrected():
    """abs and avg are one edit apart and both are real, so a short name has no safe
    correction and must be left alone."""
    for sql in ("SELECT abs(x) FROM t", "SELECT avg(x) FROM t", "SELECT abz(x) FROM t"):
        assert correct_function_names(sql)[1] is None


def test_a_table_name_is_not_read_as_a_function():
    sql = "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups WHERE TaskGroups.Id > 1"
    assert correct_function_names(sql) == (sql, None)
