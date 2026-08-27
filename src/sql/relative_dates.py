"""Working out what "last year" means, rather than asking the model to.

The reference date is given to the model precisely so relative time can be resolved,
and the prompt spells out that a relative period is a whole calendar period. The model
still gets it wrong, and gets it wrong quietly.

Asked "show me the tasks I completed last year" against a reference date in August
2026, it first wrote a rolling window, August 2024 to August 2025, which is not any
year. Told in the prompt to use calendar years, it then wrote 2024 to 2025, which is
the wrong calendar year. Both returned zero, and zero happened to be the correct
answer for 2025 as well, so nothing about the output distinguished a right answer from
a wrong query.

This is arithmetic on a date. There is no reason for a language model to be involved
in it, and every reason not to be: the failure is invisible, the correct answer is a
one line calculation, and it can be tested.

So when the question names a relative period, the range is computed here and the
model's dates are replaced with it. Only the literals change; which column they apply
to, and every other condition, stay exactly as written.

Safety is the same as the other guards. This runs before `safety.check_query` and
before the permission scope, it can only move a date boundary within a query that is
already scoped afterwards, and a botched rewrite produces malformed SQL that is
rejected rather than run.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from src.router import question_text

# Each entry maps a phrase to a function from the reference date to a half open range.
# Half open throughout, matching how the schema description tells the model to write
# them, so a task starting on the last day of a period is inside it.


def _year(reference: date, offset: int) -> tuple[date, date]:
    year = reference.year + offset
    return date(year, 1, 1), date(year + 1, 1, 1)


def _month(reference: date, offset: int) -> tuple[date, date]:
    month = reference.month + offset
    year = reference.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last) + timedelta(days=1)


def _week(reference: date, offset: int) -> tuple[date, date]:
    monday = reference - timedelta(days=reference.weekday()) + timedelta(weeks=offset)
    return monday, monday + timedelta(days=7)


def _day(reference: date, offset: int) -> tuple[date, date]:
    day = reference + timedelta(days=offset)
    return day, day + timedelta(days=1)


_PERIODS: tuple[tuple[re.Pattern[str], object], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE | re.UNICODE), resolve)
    for pattern, resolve in (
        (r"\b(?:this|current)\s+year\b|السنه\s+دي|العام\s+ده", lambda d: _year(d, 0)),
        (r"\blast\s+year\b|\bprevious\s+year\b|السنه\s+اللي\s+فاتت", lambda d: _year(d, -1)),
        (r"\b(?:this|current)\s+month\b|الشهر\s+ده", lambda d: _month(d, 0)),
        (r"\blast\s+month\b|\bprevious\s+month\b|الشهر\s+اللي\s+فات", lambda d: _month(d, -1)),
        (r"\b(?:this|current)\s+week\b|الاسبوع\s+ده", lambda d: _week(d, 0)),
        (r"\blast\s+week\b|الاسبوع\s+اللي\s+فات", lambda d: _week(d, -1)),
        (r"\btoday\b|النهارده", lambda d: _day(d, 0)),
        (r"\byesterday\b|امبارح", lambda d: _day(d, -1)),
    )
)

# A comparison between a date column and a literal, which is the shape the schema
# description asks for and the shape the model writes.
_DATE_BOUND = re.compile(
    r"(?P<column>(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(?:StartDate|EndDate|TaskStateDate))"
    r"\s*(?P<operator>>=|<=|>|<)\s*'(?P<value>[^']*)'",
    re.IGNORECASE,
)


def resolve(question: str, today: date) -> tuple[date, date] | None:
    """The range a relative period in the question means, or None if it names none."""
    normalised = question_text.for_matching(question)
    for pattern, compute in _PERIODS:
        if pattern.search(normalised):
            return compute(today)
    return None


def correct_relative_range(sql: str, question: str, today: date) -> tuple[str, str | None]:
    """Replace the model's date literals with the range the question actually named.

    Returns the query and, when it changed, a note for the request log. Unchanged when
    the question names no relative period, or when the model already had it right, or
    when the query carries no date bounds for this to correct.
    """
    wanted = resolve(question, today)
    if wanted is None:
        return sql, None
    if not _DATE_BOUND.search(sql):
        return sql, None

    start, end = wanted
    replaced: list[str] = []

    def rewrite(match: re.Match[str]) -> str:
        operator = match.group("operator")
        # A lower bound becomes the start of the period, an upper bound its end. Which
        # is which comes from the operator, not from the value, because the value is
        # the thing being corrected.
        value = start if operator in (">=", ">") else end
        boundary = ">=" if operator in (">=", ">") else "<"
        written = f"{match.group('column')} {boundary} '{value.isoformat()}'"
        if written != match.group(0):
            replaced.append(match.group("value"))
        return written

    rewritten = _DATE_BOUND.sub(rewrite, sql)
    if not replaced:
        return sql, None

    note = (
        f"corrected the date range to {start.isoformat()} up to {end.isoformat()}, "
        f"which is what the question's period means relative to {today.isoformat()}"
    )
    return rewritten, note
