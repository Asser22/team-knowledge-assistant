"""Repairing the shapes of broken SQL the model produces often enough to name.

Not a parser and not a general fixer. Each shape here was produced repeatedly on a
real question, is unambiguous about what was meant, and is repaired by putting back a
keyword that was dropped rather than by guessing at intent.

The one that prompted the module: asked "عندي كام تاسك إجمالاً؟", how many tasks do I
have in total, the model wrote

    SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups
    AND (TaskGroups.IsDeleted = 0 OR TaskGroups.IsDeleted IS NULL)

with no WHERE in it. The permission scope was then wrapped around a statement that
does not parse, and the whole thing failed with "near AND: syntax error". The question
fell through to searching prose and came back with no number, twice in a row.

Left alone, a statement like this fails safely: nothing runs and the count is
unavailable. It is repaired anyway because the failure is invisible from outside, the
intent is not in doubt, and the alternative is a question that reliably has no answer.

Anything not on this list is left to fail. A repair that guessed would turn a query
that refuses into one that answers something nobody asked.
"""

from __future__ import annotations

import re

# A condition hanging off the FROM clause with no WHERE to hold it. The alias is
# optional, and the statement must have no WHERE anywhere, so a query with a real
# WHERE further down is never touched.
_AND_INSTEAD_OF_WHERE = re.compile(
    r"(?P<from>\bFROM\s+(?P<table>[A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\s+(?:AS\s+)?(?!AND\b|WHERE\b|JOIN\b|LEFT\b|GROUP\b|ORDER\b|LIMIT\b)"
    r"[A-Za-z_][A-Za-z0-9_]*)?)"
    r"\s+AND\s+",
    re.IGNORECASE,
)

_HAS_WHERE = re.compile(r"\bWHERE\b", re.IGNORECASE)


def repair(sql: str) -> tuple[str, str | None]:
    """Put back a keyword the model dropped, when the shape leaves no doubt which.

    Returns the query and, when it changed, a note for the request log.
    """
    if _HAS_WHERE.search(sql):
        return sql, None

    match = _AND_INSTEAD_OF_WHERE.search(sql)
    if match is None:
        return sql, None

    rewritten = f"{sql[: match.start()]}{match.group('from')} WHERE {sql[match.end() :]}"
    note = (
        "put back a WHERE the query was missing: the condition was joined to the table "
        "with AND and there was no WHERE anywhere in the statement, so it could not run"
    )
    return rewritten, note
