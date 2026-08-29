"""Leaving out the twelve rows whose end precedes their start.

Asked which of their tasks took the shortest time, the system answered with a task
lasting minus 346 days: it ends on 10 January 2019 and starts on 23 December 2019.
Twelve task groups out of 172,062 are recorded this way. Sorted by duration they come
first every time, so every question about the shortest task is answered by one of them,
and a negative number of days is the one answer nobody has to check to know is wrong.

The rows are not filtered out of the data, only out of arithmetic on their dates. They
count in every total, and a question about them by name still finds them. What they
cannot do is have a duration, because the quantity is not defined for them.

That is the useful distinction. The alternative was to show the negative number and
explain it, which puts the burden of the data entry problem on whoever asked a
reasonable question, and answers "which task was quickest" with a task that was not.
"""

from __future__ import annotations

import re

# A duration being computed from the two dates, in either order of subtraction and
# whatever the julianday call is spelled around it.
_DURATION = re.compile(
    r"julianday\s*\([^()]*(?:EndDate|StartDate)[^()]*\)\s*-\s*"
    r"julianday\s*\([^()]*(?:StartDate|EndDate)[^()]*\)",
    re.IGNORECASE,
)

_ALREADY_GUARDED = re.compile(r"EndDate\s*>=?\s*[A-Za-z_.]*StartDate", re.IGNORECASE)
_GUARD = "TaskGroups.EndDate >= TaskGroups.StartDate"


def require_a_real_duration(sql: str) -> tuple[str, str | None]:
    """The query with rows that cannot have a duration left out of it."""
    if not _DURATION.search(sql) or _ALREADY_GUARDED.search(sql):
        return sql, None

    if re.search(r"\bWHERE\b", sql, re.IGNORECASE):
        rewritten = re.sub(r"\bWHERE\b", f"WHERE {_GUARD} AND", sql, count=1, flags=re.IGNORECASE)
    else:
        # No WHERE to extend. Anything after the table list has to stay after the new
        # clause, so the insertion goes before the first of them rather than at the end.
        tail = re.search(r"\b(GROUP\s+BY|ORDER\s+BY|LIMIT)\b", sql, re.IGNORECASE)
        at = tail.start() if tail else len(sql)
        rewritten = f"{sql[:at].rstrip()} WHERE {_GUARD} {sql[at:].lstrip()}".rstrip()

    return rewritten, (
        "left out the rows whose end date precedes their start date, twelve in the "
        "whole database, which have no duration to compare"
    )
