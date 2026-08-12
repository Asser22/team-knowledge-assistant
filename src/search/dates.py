"""Time expression detection, Phase 5 Improvement 5.

Questions such as "what happened in March" are handled by filtering, not by
searching. Without this the system would search seven years of data and hope
March content appears near the top, which is unreliable (design doc 9.7).

Both English and Egyptian dialect expressions are recognised. The parsing is
rule based rather than model based because a date range must be exact.
"""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta


@dataclass
class DateRange:
    start: datetime
    end: datetime

    def as_tuple(self) -> tuple[datetime, datetime]:
        return self.start, self.end


_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
    # Arabic month names, both the Levantine/Gulf and Egyptian spellings in use
    "يناير": 1,
    "فبراير": 2,
    "مارس": 3,
    "ابريل": 4,
    "أبريل": 4,
    "مايو": 5,
    "يونيو": 6,
    "يوليو": 7,
    "اغسطس": 8,
    "أغسطس": 8,
    "سبتمبر": 9,
    "اكتوبر": 10,
    "أكتوبر": 10,
    "نوفمبر": 11,
    "ديسمبر": 12,
}

_QUARTERS = {1: (1, 3), 2: (4, 6), 3: (7, 9), 4: (10, 12)}

# Arabic letters only. Arabic punctuation such as ؟ and ، sits in the same Unicode
# block as the letters, so a block-wide range would treat "مارس؟" as one word and
# the month would never match.
_ARABIC_LETTER = r"ء-يٱ-ۓ"


def _day_bounds(start: date, end: date) -> DateRange:
    return DateRange(
        start=datetime.combine(start, time.min),
        end=datetime.combine(end, time.max),
    )


def _month_range(year: int, month: int) -> DateRange:
    last = monthrange(year, month)[1]
    return _day_bounds(date(year, month, 1), date(year, month, last))


def _quarter_range(year: int, quarter: int) -> DateRange:
    first_month, last_month = _QUARTERS[quarter]
    last_day = monthrange(year, last_month)[1]
    return _day_bounds(date(year, first_month, 1), date(year, last_month, last_day))


def _previous_month(today: date) -> DateRange:
    year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return _month_range(year, month)


def _previous_quarter(today: date) -> DateRange:
    current = (today.month - 1) // 3 + 1
    if current == 1:
        return _quarter_range(today.year - 1, 4)
    return _quarter_range(today.year, current - 1)


def parse_time_expression(question: str, today: date | None = None) -> DateRange | None:
    """Return the date range a question refers to, or None if it names no period."""
    today = today or date.today()
    text = question.lower().strip()

    # Explicit year, e.g. "in 2024" / "سنة 2024"
    explicit_year = re.search(r"\b(20\d{2})\b", text)

    # Relative expressions, English and Egyptian dialect
    if re.search(r"\b(last|previous|past)\s+month\b", text) or re.search(
        r"الشهر\s+(اللي\s+فات|الماضي|السابق)", text
    ):
        return _previous_month(today)

    if re.search(r"\b(this|current)\s+month\b", text) or re.search(r"الشهر\s+ده", text):
        return _month_range(today.year, today.month)

    if re.search(r"\b(last|previous|past)\s+quarter\b", text) or re.search(
        r"الربع\s+(اللي\s+فات|الماضي|السابق)", text
    ):
        return _previous_quarter(today)

    if re.search(r"\b(this|current)\s+quarter\b", text) or re.search(r"الربع\s+ده", text):
        return _quarter_range(today.year, (today.month - 1) // 3 + 1)

    if re.search(r"\b(last|previous|past)\s+year\b", text) or re.search(
        r"السنه\s+(اللي\s+فاتت|الماضيه)|السنة\s+(اللي\s+فاتت|الماضية)", text
    ):
        return _day_bounds(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))

    if re.search(r"\b(this|current)\s+year\b", text) or re.search(r"السنه\s+دي|السنة\s+دي", text):
        return _day_bounds(date(today.year, 1, 1), date(today.year, 12, 31))

    if match := re.search(r"\b(last|past)\s+(\d+)\s+days?\b", text):
        days = int(match.group(2))
        return _day_bounds(today - timedelta(days=days), today)

    if re.search(r"\b(last|past)\s+week\b", text) or re.search(
        r"الاسبوع\s+(اللي\s+فات|الماضي)", text
    ):
        return _day_bounds(today - timedelta(days=7), today)

    if re.search(r"\b(today|النهارده|اليوم)\b", text):
        return _day_bounds(today, today)

    if re.search(r"\b(yesterday|امبارح|أمبارح)\b", text):
        yesterday = today - timedelta(days=1)
        return _day_bounds(yesterday, yesterday)

    # Quarter by number, e.g. "Q3" / "Q3 2024"
    if match := re.search(r"\bq([1-4])\b", text):
        quarter = int(match.group(1))
        year = int(explicit_year.group(1)) if explicit_year else today.year
        return _quarter_range(year, quarter)

    # Month by name, e.g. "in March" / "في مارس" / "March 2025"
    for name, month in _MONTHS.items():
        if re.search(rf"(?<![\w{_ARABIC_LETTER}]){re.escape(name)}(?![\w{_ARABIC_LETTER}])", text):
            year = int(explicit_year.group(1)) if explicit_year else today.year
            # A month later in the current year than today usually means last year.
            if not explicit_year and month > today.month:
                year = today.year - 1
            return _month_range(year, month)

    if explicit_year:
        year = int(explicit_year.group(1))
        return _day_bounds(date(year, 1, 1), date(year, 12, 31))

    return None
