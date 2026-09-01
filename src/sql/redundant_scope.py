"""Removing a condition that restates the permission boundary.

Asked how many tasks are visible to them, the model wrote
`WHERE TaskGroups.IsVisible = 1`. There is no such column, so the query failed and a
four part question came back unanswered, twice, because the second attempt wrote the
same thing.

The column does not exist because the concept does not need one. Visibility is the
permission scope, and the scope is added by our own code after the model has written
its query, to every query, without being asked. A model that writes a visibility test
has understood the question correctly and reached for a mechanism this schema does not
have.

So the condition is removed rather than repaired. Removing it changes nothing about
which rows are counted: the scope that follows restricts them to exactly the rows the
invented column was meant to describe.
"""

from __future__ import annotations

import re

from src.sql import prune

# A test against a column that would mean "this row is one you may see". None of these
# exists. Each is the model naming the permission boundary rather than relying on it.
_INVENTED_VISIBILITY = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
    r"(?:IsVisible|Visible|IsAccessible|Accessible|CanView|CanSee|IsMine|HasAccess)"
    r"\s*(?:=|IS)\s*(?:1|0|TRUE|FALSE|:permitted_user_id)",
    re.IGNORECASE,
)


# A WHERE with nothing left after it, with or without the semicolon the model likes to
# add, and with or without a clause that legitimately follows.
_EMPTY_WHERE = re.compile(
    r"\s*\bWHERE\b\s*(?=;|\s*$|\s*(?:GROUP\s+BY|ORDER\s+BY|LIMIT|HAVING)\b)",
    re.IGNORECASE,
)


def drop_restated_scope(sql: str) -> tuple[str, str | None]:
    """The query without a condition that repeats what the permission scope does."""
    if not _INVENTED_VISIBILITY.search(sql):
        return sql, None

    rewritten = prune.remove_predicates(sql, _INVENTED_VISIBILITY)
    if rewritten == sql:
        return sql, None

    # The condition was often the only one in the clause, which leaves the word WHERE
    # standing on its own. The row limit is appended after this, so what reached the
    # database was "... WHERE LIMIT 1000" and the syntax error read as a fault in the
    # question rather than in the repair.
    rewritten = _EMPTY_WHERE.sub("", rewritten).strip()

    return rewritten, (
        "removed a test against a visibility column, which this schema does not have "
        "and does not need: the permission scope added afterwards restricts the rows "
        "to exactly the ones that test was reaching for"
    )
