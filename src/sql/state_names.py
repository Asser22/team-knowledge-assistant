"""Correcting a state name the model spelled differently from the database.

State comparisons are string equality, and SQLite compares strings case sensitively.
So a query asking for `s.Title = 'Waiting for Approve'` returns zero, because the value
stored is `Waiting for approve` with a small a. There is one row in that state and the
answer was 0.

That is the worst shape a wrong answer can take here. Zero is a plausible figure, it
carries no hint that anything went wrong, and the criteria line beside it names the
state correctly because it is read from the query rather than from the database.

Getting capitalisation right every time is not something to ask of a model. The eight
state names are fixed, known, and few, so a literal that matches one of them apart
from case or spacing is rewritten to the stored spelling. Anything that matches none
is left alone for the query to return nothing, which at least is honest.

Safety is the same as the other corrections: this runs before the safety check and
before the permission scope, and it changes a literal rather than the shape of the
query, so the worst it can do is produce SQL the safety check rejects.
"""

from __future__ import annotations

import re

# The eight rows of TaskStates, exactly as stored. Written down rather than read from
# the database so that a correction never depends on a connection being available, and
# so that a change to the table shows up as a test failure rather than as silence.
STATE_NAMES = (
    "New",
    "Completed",
    "In Progress",
    "Ended",
    "Draft",
    "Cancelled",
    "Waiting for approve",
    "Rejected",
)

_BY_SHAPE = {re.sub(r"\s+", " ", name).strip().lower(): name for name in STATE_NAMES}

# A literal being compared against the state column, in any of the aliases the model
# uses for TaskStates.
_STATE_LITERAL = re.compile(
    r"(?P<before>\b(?:s|st|state|states|ts|taskstates)\s*\.\s*Title\s*"
    r"(?:=|<>|!=|\bLIKE\b)\s*)'(?P<value>[^']*)'",
    re.IGNORECASE,
)

# The same, inside an IN list, where several literals sit together.
_STATE_LIST = re.compile(
    r"\b(?:s|st|state|states|ts|taskstates)\s*\.\s*Title\s*(?:\bNOT\s+IN\b|\bIN\b)\s*\(([^)]*)\)",
    re.IGNORECASE,
)


def _stored_spelling(value: str) -> str | None:
    """The name as the database holds it, when this is that name written differently."""
    return _BY_SHAPE.get(re.sub(r"\s+", " ", value).strip().lower())


def correct_state_names(sql: str) -> tuple[str, str | None]:
    """Rewrite state literals to the spelling stored in TaskStates.

    Returns the query and, when anything changed, a note for the request log.
    """
    changed: list[str] = []

    def one(match: re.Match[str]) -> str:
        stored = _stored_spelling(match.group("value"))
        if stored is None or stored == match.group("value"):
            return match.group(0)
        changed.append(f"{match.group('value')} to {stored}")
        return f"{match.group('before')}'{stored}'"

    rewritten = _STATE_LITERAL.sub(one, sql)

    def many(match: re.Match[str]) -> str:
        inner = match.group(1)

        def item(literal: re.Match[str]) -> str:
            stored = _stored_spelling(literal.group(1))
            if stored is None or stored == literal.group(1):
                return literal.group(0)
            changed.append(f"{literal.group(1)} to {stored}")
            return f"'{stored}'"

        return match.group(0).replace(inner, re.sub(r"'([^']*)'", item, inner))

    rewritten = _STATE_LIST.sub(many, rewritten)

    if not changed:
        return sql, None

    note = (
        "corrected the spelling of " + "; ".join(changed) + ", which is how the state "
        "is stored. String comparison is case sensitive, so the query would otherwise "
        "have matched nothing and returned zero"
    )
    return rewritten, note
