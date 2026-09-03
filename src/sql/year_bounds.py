"""A year written as a function on the column, rewritten as the range it means.

Asked "كام تاسك ليا بدأت في 2019؟" the model wrote

    strftime('%Y', TaskGroups.StartDate) = '2019'

which counts the right rows and is wrong in three ways that have nothing to do with
the count.

It cannot use an index. Wrapping the column in a function means the planner has to
read every row and compute the year for each one, where a range over the bare column
is a seek. This system has already lost a question to a slow count: one took 18.5
seconds against a 10 second budget, was cancelled, and fell through to the search path,
which answered a counting question out of prose.

It is not portable. `strftime` is SQLite. The database this connects to in production
is SQL Server, where that statement does not run at all, so a query that looks correct
here fails there.

It cannot be described. The criteria line is what makes a number checkable, and the
best it can say about a function is "where the year is 2019". A range says
`>= 2019-01-01` and `< 2020-01-01`, which is the boundary itself, and a reader can see
at a glance which side of midnight on New Year's Eve a task falls.

So the extraction is rewritten into a half-open range over the bare column. Half-open
rather than BETWEEN: `BETWEEN '2019-01-01' AND '2019-12-31'` silently drops anything
timestamped later than midnight on the last day of the year.

Only equality against a literal is rewritten. `>`, `<`, `IN` and `LIKE` over an
extracted year mean things a single range does not, and a wrong rewrite turns a query
that answers the wrong question into one that answers a different wrong question,
which is worse than leaving it alone.

This runs before the safety check and before the permission scope, like every other
correction, so it can only reshape a filter inside that scope, and a botched rewrite
produces malformed SQL that is rejected rather than a query that reads more than it
should.
"""

from __future__ import annotations

import re

_COLUMN = r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?[A-Za-z_][A-Za-z0-9_]*"

# Every way the model writes "the year of this column", across the dialects it has
# been trained on. The column is captured; the surrounding CAST, if any, is discarded
# because the comparison is rewritten away with it.
_YEAR_OF = (
    rf"strftime\(\s*'%Y'\s*,\s*({_COLUMN})\s*\)",
    rf"YEAR\(\s*({_COLUMN})\s*\)",
    rf"EXTRACT\(\s*YEAR\s+FROM\s+({_COLUMN})\s*\)",
)
_MONTH_OF = (rf"strftime\(\s*'%Y-%m'\s*,\s*({_COLUMN})\s*\)",)

# A CAST around the extraction, which the model adds when it compares against a bare
# number rather than a quoted string.
_CAST = r"(?:CAST\s*\(\s*)?"
_AS_TYPE = r"(?:\s*AS\s+(?:INT|INTEGER|BIGINT|SIGNED|NUMERIC)\s*\))?"

_YEAR_EQUALS = [
    re.compile(_CAST + pattern + _AS_TYPE + r"\s*=\s*'?(\d{4})'?", re.IGNORECASE)
    for pattern in _YEAR_OF
]
_MONTH_EQUALS = [
    re.compile(_CAST + pattern + _AS_TYPE + r"\s*=\s*'(\d{4})-(\d{2})'", re.IGNORECASE)
    for pattern in _MONTH_OF
]


def _range(column: str, start: str, end: str) -> str:
    return f"({column} >= '{start}' AND {column} < '{end}')"


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def as_a_range(sql: str) -> tuple[str, str | None]:
    """Rewrite year and month extractions into half-open ranges over the bare column.

    Returns the query and a note naming what was rewritten, or None when nothing was.
    """
    rewritten: list[str] = []

    def year(match: re.Match[str]) -> str:
        column, found = match.group(1), int(match.group(2))
        rewritten.append(f"the year {found}")
        return _range(column, f"{found}-01-01", f"{found + 1}-01-01")

    def month(match: re.Match[str]) -> str:
        column, found, in_month = match.group(1), int(match.group(2)), int(match.group(3))
        # A month outside 1 to 12 is not a month. Left alone rather than turned into a
        # range that starts in a month that does not exist.
        if not 1 <= in_month <= 12:
            return match.group(0)
        after_year, after_month = _next_month(found, in_month)
        rewritten.append(f"{found}-{in_month:02d}")
        return _range(column, f"{found}-{in_month:02d}-01", f"{after_year}-{after_month:02d}-01")

    # Months first: '%Y-%m' contains '%Y', so rewriting years first would leave the
    # month pattern unrecognisable.
    for pattern in _MONTH_EQUALS:
        sql = pattern.sub(month, sql)
    for pattern in _YEAR_EQUALS:
        sql = pattern.sub(year, sql)

    if not rewritten:
        return sql, None
    return sql, "wrote " + ", ".join(rewritten) + " as a date range over the column"
