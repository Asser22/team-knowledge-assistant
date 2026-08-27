"""Removing a date range the question never asked for.

The problem, found by demonstration. Asked "what is the last task title I completed",
the model wrote a query restricted to `StartDate >= '2026-01-01' AND StartDate <
'2026-08-25'`. The question mentions no period at all. The person had completed
nothing that started this year, so the query returned no rows and the answer was
empty, which reads as "you have completed nothing" rather than as "I narrowed your
question and then answered the narrower one".

This is the same failure as the invented identity condition that `identity_filter`
exists for, in a different column, and it is worse in one respect: an over-narrow
count is a number somebody may notice is small, while an over-narrow lookup is simply
nothing, and nothing looks like an honest answer.

The reference date is given to the model so that relative time works at all, and it
appears to treat a date it has been handed as a date it should use. So the rule is
enforced here rather than only asked for in the prompt.

What counts as asking for a period. A bounded expression: a year, a month, "this
year", "last month", "since March", "in the past 30 days", and their Arabic
equivalents. Not an open-ended one: "so far", "until now", "in total", "لحد دلوقتي".
Those place no bound on anything, and treating them as a period is how "how many have
I completed so far" would come back restricted to this year.

Safety is `prune`'s: this runs before the safety check and before the permission
scope, so it can only widen within that scope, and a botched removal produces
malformed SQL that is rejected rather than a query that leaks.
"""

from __future__ import annotations

import re

from src.router import question_text
from src.sql import prune

# A comparison between a date column and a literal date. Only literals are considered:
# a comparison against another column is structural rather than a period filter.
# Only the columns that carry *when a task happened*. EndDate is deliberately absent.
#
# It was here, and the guard removed a correct condition. Asked "how many of my tasks
# are overdue", the model wrote exactly the right query, comparing EndDate against the
# reference date, and this stripped it because "overdue" names no period: the answer
# became the count of everything unfinished, 13,075 where it should be 718.
#
# A comparison against EndDate is a deadline test, not a period filter. "Overdue",
# "late", "due next week" are all questions about a deadline, and the deadline is the
# subject of the question rather than a window the model invented around it. The fault
# this guard exists for has only ever been an invented range over the task's own date.
_DATE_PREDICATE = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
    r"(?:StartDate|TaskStateDate|LastModificationDate|CreationDate)"
    r"\s*(?:>=|<=|>|<|=)\s*'[^']*'",
    re.IGNORECASE,
)

_MONTHS = (
    r"january|february|march|april|may|june|july|august|september|october|november"
    r"|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
    r"|يناير|فبراير|مارس|ابريل|ابريل|مايو|يونيو|يوليو|اغسطس|اغسطس|سبتمبر|اكتوبر"
    r"|اكتوبر|نوفمبر|ديسمبر"
)

# A period the question actually named. Kept narrow: a marker that fires too easily
# lets the invented range through, and the cost of missing one is a query that is
# wider than intended, which shows up as a number that is too large rather than as
# silence.
_BOUNDED_PERIOD = re.compile(
    r"\b(?:19|20)\d{2}\b"  # a year
    rf"|\b(?:{_MONTHS})\b"
    r"|\b(?:this|last|past|previous|next|current)\s+"
    r"(?:year|month|week|quarter|day|days|weeks|months|years)\b"
    r"|\b(?:today|yesterday|tomorrow|tonight)\b"
    # "Since" only when something time-shaped follows it. English uses it for cause
    # as well: "tell me the assignees since I want to see who was on that task" is not
    # a question about a period, and reading it as one let an invented range through
    # into a question that named no time at all.
    r"|\bsince\s+(?:\d|january|february|march|april|may|june|july|august|september"
    r"|october|november|december|last|the\s+start|then|yesterday)"
    r"|\bbetween\b|\bbefore\b|\bafter\b|\bduring\b"
    r"|\bin\s+the\s+(?:last|past)\b"
    r"|\b(?:q1|q2|q3|q4)\b"
    r"|السنه دي|السنه دي|السنه اللي فاتت|السنه اللي فاتت"
    r"|الشهر ده|الشهر اللي فات|الاسبوع ده|الاسبوع ده|الاسبوع اللي فات"
    r"|النهارده|النهارده|امبارح|امبارح|بكره|بكره"
    r"|من تاريخ|في شهر|في شهر|خلال",
    re.IGNORECASE | re.UNICODE,
)


def names_a_period(question: str) -> bool:
    """Whether the question asked for a time range at all.

    Matched against the normalised question, because "السنه اللي فاتت" and
    "السنه اللي فاتت" are the same phrase and only one of them was written down here.
    """
    return bool(_BOUNDED_PERIOD.search(question_text.for_matching(question)))


def drop_unrequested_date_filter(sql: str, question: str) -> tuple[str, str | None]:
    """Strip date comparisons when the question named no period.

    Returns the query and, when something was removed, a note for the request log.
    """
    if names_a_period(question):
        return sql, None
    if not _DATE_PREDICATE.search(sql):
        return sql, None

    rewritten = prune.remove_predicates(sql, _DATE_PREDICATE)
    if rewritten == sql:
        return sql, None

    note = (
        "removed a date range the question did not ask for, which would have answered "
        "a narrower question than the one asked"
    )
    return rewritten, note
