"""Removing a condition that says what the permission scope already says.

Asked for the count of all their tasks, "this includes assigned to me and created by
me", the model wrote both halves out:

    WHERE TaskGroups.Id IN (SELECT TaskGroupId FROM Tasks WHERE AssigneeId = :me)
       OR TaskGroups.Id IN (SELECT TaskGroupId FROM TaskGroups WHERE CreatedBy = :me)

Every query this system runs already has exactly that applied to it afterwards, by our
own code, whether the model writes it or not. Restating it changes nothing about the
answer and breaks the query two ways: the second subquery selects TaskGroupId from
TaskGroups, which has no such column, and it mentions TaskGroups a second time, which
the scoping cannot wrap. The count was refused, the question fell through to the
records, and the person was told the records do not contain the count of their tasks.

The condition is removed rather than repaired because it is redundant by construction.
There is no reading of "assigned to me or created by me" that the permission scope does
not already enforce, so taking it out cannot widen what an answer reaches.

Only the pair is removed. One half on its own is a real restriction: "tasks assigned to
me" is narrower than "tasks I can see", and `identity_filter` decides that case.
"""

from __future__ import annotations

import re

# The asker's own identity, tested through either role, as a bracketed condition.
_ASSIGNED = r"[A-Za-z_.]*Id\s+IN\s*\(\s*SELECT\s+TaskGroupId\s+FROM\s+Tasks\s+WHERE\s+AssigneeId\s*=\s*:permitted_user_id[^)]*\)"
_CREATED_SUBQUERY = r"[A-Za-z_.]*Id\s+IN\s*\(\s*SELECT\s+TaskGroupId\s+FROM\s+TaskGroups\s+WHERE\s+TaskGroupCreatorId\s*=\s*:permitted_user_id[^)]*\)"
_CREATED_DIRECT = r"[A-Za-z_.]*TaskGroupCreatorId\s*=\s*:permitted_user_id"

_BOTH_ROLES = re.compile(
    rf"\(?\s*(?:{_ASSIGNED})\s+OR\s+(?:{_CREATED_SUBQUERY}|{_CREATED_DIRECT})\s*\)?"
    rf"|\(?\s*(?:{_CREATED_SUBQUERY}|{_CREATED_DIRECT})\s+OR\s+(?:{_ASSIGNED})\s*\)?",
    re.IGNORECASE,
)

_LEFTOVER = re.compile(
    r"\bWHERE\s+AND\b|\bAND\s+AND\b|\bWHERE\s*(?=(?:GROUP|ORDER|LIMIT|\)|;|$))", re.I
)


def drop_restated_scope(sql: str) -> tuple[str, str | None]:
    """The query without a condition the permission scope already applies."""
    if not _BOTH_ROLES.search(sql):
        return sql, None

    rewritten = _BOTH_ROLES.sub(" 1=1 ", sql)
    rewritten = re.sub(r"\s+", " ", rewritten).strip()
    if rewritten == sql:
        return sql, None
    return rewritten, (
        "removed a condition restating the permission scope, that the tasks be assigned "
        "to or created by the person asking. Every query here has that applied to it "
        "afterwards, so writing it again narrows nothing and cannot be scoped twice"
    )
