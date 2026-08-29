"""Repairing a SQL function the model misspelled.

Asked which of their tasks took the longest, the model wrote

    CAST(JULIARY(EndDate) - JULIARY(StartDate) AS INTEGER)

where the function is `julianday`. SQLite rejects the statement, the count is
unavailable, and the question falls through to searching prose, which answers that the
records do not say how long each task took. The person is told the data is missing when
the data is there and one identifier was mistyped.

This is the same shape as `column_names`, one level down: a name the model knows and
spelled wrong. It is handled the same way and for the same reason, that a second round
trip to the model is a poor way to fix a slip a person would correct at a glance.

The repair is by edit distance rather than by a list of misspellings, because the list
would only ever contain the ones already seen. A name is corrected only when it is not
a real function, and lies within one edit of exactly one function this schema uses. Two
candidates at the same distance leave it alone: a wrong guess turns a query that fails
loudly into one that answers the wrong question, which is the worse outcome.
"""

from __future__ import annotations

import re

from src.router.question_text import _distance

# The functions these queries legitimately use, plus the aggregates and the handful of
# scalars the schema description offers. A name outside this set is not corrected
# towards it, so an unknown function still fails as it should.
_KNOWN = frozenset(
    {
        "julianday",
        "strftime",
        "date",
        "datetime",
        "time",
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "total",
        "round",
        "cast",
        "abs",
        "length",
        "substr",
        "upper",
        "lower",
        "trim",
        "replace",
        "instr",
        "coalesce",
        "ifnull",
        "nullif",
        "group_concat",
        "printf",
        "iif",
    }
)

# A name immediately followed by an opening bracket is being called. The lookahead
# keeps the bracket out of the match so the replacement does not have to put it back.
_CALL = re.compile(r"\b([A-Za-z_][A-Za-z_0-9]*)\s*(?=\()")


def correct_function_names(sql: str) -> tuple[str, str | None]:
    """The statement with misspelled function names repaired, and what was changed."""
    repaired: dict[str, str] = {}

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        lowered = name.lower()
        if lowered in _KNOWN:
            return name
        nearest = _nearest(lowered)
        if nearest is None:
            return name
        repaired[name] = nearest.upper() if name.isupper() else nearest
        return repaired[name]

    corrected = _CALL.sub(replace, sql)
    if not repaired:
        return sql, None
    changed = ", ".join(f"{wrong} to {right}" for wrong, right in sorted(repaired.items()))
    return corrected, f"corrected {changed}"


# How much of the name has to match before the rest is treated as a slip. The fault
# that prompted this was JULIARY for julianday, which is three edits away: the tail of
# a long identifier was dropped and finished from memory. Distance alone is too loose
# at three, so the start of the name has to agree as well. A typed identifier goes
# wrong at the end far more often than at the beginning.
_SHARED_PREFIX = 5
_FURTHEST = 3


def _nearest(name: str) -> str | None:
    """The one function this can only be a misspelling of, or None if it is unclear."""
    # Short names sit close to each other by accident: "abs" and "avg" are one edit
    # apart and both are real, so a short misspelling has no safe correction.
    if len(name) < 6:
        return None
    matches = [
        known
        for known in _KNOWN
        if known[:_SHARED_PREFIX] == name[:_SHARED_PREFIX]
        and _distance(name, known, _FURTHEST) is not None
    ]
    return matches[0] if len(matches) == 1 else None
