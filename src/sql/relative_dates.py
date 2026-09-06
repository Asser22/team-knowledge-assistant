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
        # Forward periods are here for the same reason the backward ones are. Every
        # deadline question is about one: "what is due next week" is the commonest
        # thing anybody asks a task system, and with none of these recognised the
        # model's own range stood unchecked. Asked what was due next month against a
        # reference date in September, it answered with September, so "next month"
        # returned this month's work and nothing on screen said otherwise.
        (r"\b(?:this|current)\s+year\b|السنه\s+دي|العام\s+ده", lambda d: _year(d, 0)),
        (r"\blast\s+year\b|\bprevious\s+year\b|السنه\s+اللي\s+فاتت", lambda d: _year(d, -1)),
        (r"\bnext\s+year\b|السنه\s+الجايه|العام\s+الجاي|السنه\s+القادمه", lambda d: _year(d, 1)),
        (r"\b(?:this|current)\s+month\b|الشهر\s+ده", lambda d: _month(d, 0)),
        (r"\blast\s+month\b|\bprevious\s+month\b|الشهر\s+اللي\s+فات", lambda d: _month(d, -1)),
        (r"\bnext\s+month\b|الشهر\s+الجاي|الشهر\s+القادم", lambda d: _month(d, 1)),
        (r"\b(?:this|current)\s+week\b|الاسبوع\s+ده", lambda d: _week(d, 0)),
        (r"\blast\s+week\b|الاسبوع\s+اللي\s+فات", lambda d: _week(d, -1)),
        (r"\bnext\s+week\b|الاسبوع\s+الجاي|الاسبوع\s+القادم", lambda d: _week(d, 1)),
        (r"\btoday\b|النهارده", lambda d: _day(d, 0)),
        (r"\byesterday\b|امبارح", lambda d: _day(d, -1)),
        (r"\btomorrow\b|بكره|بكرا|غدا", lambda d: _day(d, 1)),
    )
)

# A comparison between a date column and a literal, which is the shape the schema
# description asks for and the shape the model writes.
# A date column compared against something. The right-hand side is deliberately wider
# than a literal.
#
# The prompt forbids CURRENT_DATE and the schema asks for literals, and the model
# writes `date('now', 'start of year')` anyway. Worse, it invents modifiers: "start of
# next year" is not one SQLite has, so that expression is NULL, every comparison
# against it is NULL, and the count came back as 0 for a question whose answer is
# 3,637. A zero from a malformed date is indistinguishable from a zero that is true.
_DATE_BOUND = re.compile(
    r"(?P<column>(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(?:StartDate|EndDate|TaskStateDate))"
    # Equality belongs here as much as the inequalities do. Left out, "how many tasks
    # are due tomorrow" kept its `EndDate = date('now', '+1 day')`, which compares a
    # column holding a time of day against a date and matches nothing: the answer was
    # 0, and the condition was not in the criteria line either, so nothing on screen
    # said a date had been involved at all.
    r"\s*(?P<operator>>=|<=|<>|!=|>|<|=)\s*"
    # strftime around a computed date is the same fault wearing a hat, and it was the
    # form "كام تاسك خلصتها من سنتين" produced.
    r"(?P<value>'[^']*'|strftime\s*\([^()]*(?:\([^()]*\))?[^()]*\)"
    r"|date\s*\([^()]*(?:\([^()]*\))?[^()]*\)|datetime\s*\([^()]*\)"
    r"|CURRENT_DATE|CURRENT_TIMESTAMP)",
    re.IGNORECASE,
)

# Whether the right-hand side is computed by the database rather than written down.
# These are always wrong here: the reference date a question is asked against is not
# always the machine's clock, and an invented modifier fails silently.
_COMPUTED_DATE = re.compile(
    r"^\s*(?:date\s*\(|datetime\s*\(|strftime\s*\(|CURRENT_)", re.IGNORECASE
)

# The modifiers SQLite understands that these questions actually produce. Evaluating
# them is what turns a wrong answer into a right one rather than into a refusal:
# "due tomorrow" means tomorrow, and substituting today for it is still wrong, just
# wrong by one day instead of by everything.
_MODIFIER = re.compile(
    # Weeks are here although SQLite has no week modifier, because the model writes
    # one: "how many tasks did I complete in the last 3 weeks" produced
    # date('now', '-3 weeks'), which SQLite evaluates to null. Unrecognised, it fell
    # back to the reference date, so the answer covered from today onwards and was 0.
    r"(?P<sign>[+-])\s*(?P<count>\d+)\s*(?P<unit>day|week|month|year)s?",
    re.IGNORECASE,
)
_START_OF = re.compile(r"start\s+of\s+(?P<unit>day|month|year)", re.IGNORECASE)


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
        # No relative period named, so there is no range to impose. A date the database
        # computes still has to go: it reads the machine's clock, which is not the
        # reference date the question is being asked against, and an invented modifier
        # such as "start of next year" is NULL rather than an error. Each one becomes
        # the reference date, which is what "now" was meant to be.
        return _replace_computed_dates(sql, today)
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
            replaced.append(match.group("value").strip("'"))
        return written

    rewritten = _DATE_BOUND.sub(rewrite, sql)
    if not replaced:
        return sql, None

    note = (
        f"corrected the date range to {start.isoformat()} up to {end.isoformat()}, "
        f"which is what the question's period means relative to {today.isoformat()}"
    )
    return rewritten, note


def _replace_computed_dates(sql: str, today: date) -> tuple[str, str | None]:
    """Turn every database-computed date bound into the reference date."""
    replaced: list[str] = []

    def rewrite(match: re.Match[str]) -> str:
        if not _COMPUTED_DATE.match(match.group("value")):
            return match.group(0)
        value = " ".join(match.group("value").split())
        replaced.append(value)
        resolved = _evaluate(value, today)
        return f"{match.group('column')} {match.group('operator')} '{resolved.isoformat()}'"

    rewritten = _DATE_BOUND.sub(rewrite, sql)
    if not replaced:
        return sql, None

    note = (
        "replaced " + "; ".join(replaced) + " with the date it works out to against "
        f"{today.isoformat()}, the date this question is being asked against. A date "
        "the database computes reads the machine's clock, and an invented modifier is "
        "null rather than an error"
    )
    return rewritten, note


def _evaluate(expression: str, today: date) -> date:
    """What a computed date expression works out to against the reference date.

    Only the modifiers these questions produce are understood. Anything else leaves
    the reference date itself, which is what this did for every expression before:
    wrong by a day beats wrong by everything, and a modifier nobody has seen is not
    worth guessing at.
    """
    resolved = today
    for modifier in _MODIFIER.finditer(expression):
        count = int(modifier.group("count"))
        if modifier.group("sign") == "-":
            count = -count
        unit = modifier.group("unit").lower()
        if unit == "day":
            resolved += timedelta(days=count)
        elif unit == "week":
            resolved += timedelta(weeks=count)
        elif unit == "month":
            resolved = _shift_months(resolved, count)
        else:
            resolved = _shift_months(resolved, 12 * count)
    for start in _START_OF.finditer(expression):
        unit = start.group("unit").lower()
        if unit == "month":
            resolved = resolved.replace(day=1)
        elif unit == "year":
            resolved = resolved.replace(month=1, day=1)
    return resolved


def _shift_months(value: date, months: int) -> date:
    """The same day of the month, that many months away, clamped to a real date.

    The 31st of a month shifted onto a month with 30 days is the 30th. SQLite rolls
    it over into the next month instead, and neither is what somebody means by "two
    years ago"; the clamp keeps the result inside the period that was named.
    """
    total = value.year * 12 + (value.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)
