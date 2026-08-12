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
