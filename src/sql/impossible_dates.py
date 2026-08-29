"""Catching a date that does not exist before it is answered with a number.

Asked "how many tasks did I complete on 29 February 2023", the system answered 0. It
is not a leap year, so there is no such day, and 0 is the count of a day that never
happened. Asked about month 13 it answered 0 again, from
`strftime('%m', TaskStateDate) = '13'`.

Zero is the worst number to be wrong about. Every other wrong answer invites a second
look because it is a quantity somebody can weigh against what they know; zero reads as
a settled fact, and "you completed nothing that day" is a sentence a person will
believe about a day they cannot remember. Neither answer is a fault in the query: both
queries are exactly what was asked for, ran correctly, and matched nothing, because
nothing can match.

So this reads the finished query rather than the question. A date reaches the query as
a literal whatever wording produced it, in Arabic or English, written in full or in
digits, and a literal is either a real date or it is not.
"""

from __future__ import annotations

import re
from datetime import date

# A written date, and a month or day pulled out with strftime and compared to a number.
_DATE_LITERAL = re.compile(r"'(\d{4})-(\d{2})-(\d{2})'")
_DATE_PART = re.compile(
    r"strftime\s*\(\s*'%(?P<part>[md])'\s*,[^)]*\)\s*(?:=|==)\s*'(?P<value>\d{1,2})'",
    re.IGNORECASE,
)

_LIMITS = {"m": (1, 12, "month"), "d": (1, 31, "day of the month")}

# The same impossibility named in the question rather than written into the query. The
# query check alone is not enough, because whether the condition reaches the SQL at all
# is up to the model: asked about month 13 on one run it wrote
# `strftime('%m', TaskStateDate) = '13'` and the check caught it, and on the next it
# wrote no month condition and answered 155, the count of everything completed. A month
# that does not exist does not exist whichever query gets written for it.
_MONTH_NUMBER = re.compile(r"\bmonth\s+(?P<value>\d{1,3})\b|\bالشهر\s+(?P<arabic>\d{1,3})\b", re.I)
_DAY_NUMBER = re.compile(r"\bday\s+(?P<value>\d{1,3})\s+of\b", re.IGNORECASE)


def impossible_date_in(sql: str) -> str | None:
    """The date the query asks about that cannot exist, or None when all of them can."""
    for year, month, day in _DATE_LITERAL.findall(sql):
        try:
            date(int(year), int(month), int(day))
        except ValueError:
            return f"{year}-{month}-{day}"

    for match in _DATE_PART.finditer(sql):
        part = match.group("part").lower()
        low, high, name = _LIMITS[part]
        if not low <= int(match.group("value")) <= high:
            return f"{name} {int(match.group('value'))}"

    return None


def impossible_date_in_question(question: str) -> str | None:
    """An impossible month or day named in the question itself, or None."""
    for match in _MONTH_NUMBER.finditer(question):
        value = match.group("value") or match.group("arabic")
        if not 1 <= int(value) <= 12:
            return f"month {int(value)}"
    for match in _DAY_NUMBER.finditer(question):
        if not 1 <= int(match.group("value")) <= 31:
            return f"day {int(match.group('value'))}"
    return None


def explain(subject: str) -> str:
    """What to say, naming the date rather than reporting an empty count."""
    return (
        f"There is no such date as {subject}, so there is nothing to count.\n\n"
        f"This is not a count of zero. A count of zero would mean the day existed and "
        f"nothing happened on it.\n\n"
        f"مافيش تاريخ اسمه {subject}، فمفيش حاجة تتعد."
    )
