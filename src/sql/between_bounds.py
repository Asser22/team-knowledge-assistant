"""A date range written with BETWEEN, rewritten as the two bounds it stands for.

Every date correction in this chain reads a bound as a column, an operator and a value.
BETWEEN writes the same thing with one column and two values, and none of them could
see it. Asked "how many tasks did I finish this year" the model wrote

    t.TaskStateDate BETWEEN DATE('now', 'start of year') AND DATE('now')

and three corrections that would each have caught something here did nothing, because
none of them recognised the shape.

What got through was worse than it looks. The count was 0, which happens to be true for
that person, and the criteria line said "tasks assigned to you, with state Completed"
and nothing about a year, because the describer reports literal comparisons and a
function call is not one. So a correct zero sat under a sentence saying it had counted
all completed work, next to an earlier answer of 1,844. Two true numbers that cannot
both be right, and nothing on screen to say what the difference was.

The dates were also computed by the database from its own clock, which the prompt
forbids for a reason: the reference date is what the question is asked against, and on
a machine whose clock has drifted the answer quietly changes.

The rewrite is exact. BETWEEN is inclusive at both ends, so it becomes >= and <=, and
nothing about which rows match changes here. What changes is that the rest of the chain
can now see it: the relative period correction replaces both values with the period the
question actually named, and the criteria line can state it.
"""

from __future__ import annotations

import re

_DATE_COLUMN = r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(?:StartDate|EndDate|TaskStateDate|LastModificationDate|CreationDate)"

# One value: a literal, or a call the database evaluates. Nested parentheses are
# allowed one deep, which covers date(...) and strftime(...) as the model writes them.
_VALUE = r"(?:'[^']*'|(?:date|datetime|strftime)\s*\([^()]*(?:\([^()]*\))?[^()]*\)|CURRENT_DATE|CURRENT_TIMESTAMP|\d{4}-\d{2}-\d{2})"

_BETWEEN = re.compile(
    rf"(?P<column>{_DATE_COLUMN})\s+BETWEEN\s+(?P<low>{_VALUE})\s+AND\s+(?P<high>{_VALUE})",
    re.IGNORECASE,
)


def as_two_bounds(sql: str) -> tuple[str, str | None]:
    """Rewrite `col BETWEEN a AND b` as `(col >= a AND col <= b)`, which it means.

    Returns the query and a note when anything changed. The rewrite is exact, so this
    never changes an answer on its own; it makes the range visible to the corrections
    that do.
    """
    found: list[str] = []

    def expand(match: re.Match[str]) -> str:
        column = match.group("column")
        found.append(column.strip())
        return f"({column} >= {match.group('low')} AND {column} <= {match.group('high')})"

    rewritten = _BETWEEN.sub(expand, sql)
    if not found:
        return sql, None
    named = ", ".join(sorted(set(found)))
    return rewritten, f"wrote the BETWEEN range on {named} as its two bounds"
