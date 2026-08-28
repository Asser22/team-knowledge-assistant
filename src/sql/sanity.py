"""Checking a count against the scope it says it counted.

Every guard in this directory fixes a mechanism the model got wrong, and each was
written after that mechanism produced a wrong number. There have been eleven of them.
The next wrong number will come from a mechanism nobody has thought of yet, and the
guards will not see it, because a guard only recognises what it was built to
recognise.

This checks the answer instead of the query, which makes it the one thing here that
does not need to anticipate the fault.

The invariant is arithmetic and holds regardless of how the query was written. Every
count is taken over rows inside one of three scopes, and the criteria line says which:

    "assigned to you"   at most the number of tasks assigned to that person
    "created by you"    at most the number they created
    neither             at most everything they can see

Conditions on a state, a date, a deadline or a progress figure can only remove rows,
never add them. So a count may equal its scope and may not exceed it. When one does,
something produced a number that is not what the sentence beside it claims, and that
is true whether the fault is in the query, in the description, or in a guard that
rewrote one of them.

Run against the historic failures, this alone would have caught: 622 completed against
238 assigned; 7,890 for a question restricted to one person's own completed work;
13,075 for work owed by somebody holding 873 tasks; and 20,962 reported as "created by
you" when that person created 20,147. Four separate mechanisms, one check.

It is deliberately a warning rather than a refusal. The number may be right and the
description wrong, which is the less likely case but not an impossible one, and a
person shown both figures can tell in seconds. Hiding the answer would take that away.
"""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.engine import Engine

_VISIBLE = (
    "(g.TaskGroupCreatorId = :u OR g.Id IN (SELECT TaskGroupId FROM Tasks "
    "WHERE AssigneeId = :u AND (IsDeleted = 0 OR IsDeleted IS NULL))) "
    "AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)"
)

_FIGURES = {
    "assigned to you": (
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        f"WHERE t.AssigneeId = :u AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL) AND {_VISIBLE}"
    ),
    "created by you": (
        "SELECT COUNT(*) FROM TaskGroups g WHERE g.TaskGroupCreatorId = :u "
        "AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)"
    ),
    "everything you can see": f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g WHERE {_VISIBLE}",
}


@lru_cache(maxsize=512)
def _figure(engine_url: str, statement: str, user_id: str) -> int:
    from sqlalchemy import create_engine

    with create_engine(engine_url).connect() as connection:
        return int(connection.execute(text(statement), {"u": user_id}).scalar() or 0)


def _scope_of(criteria: str) -> str:
    """Which of the three scopes the criteria line says the count was taken over.

    Read from the part before the permission clause, because that clause names both
    roles on every answer and would otherwise match everything.
    """
    named = criteria.split("within the tasks you can see")[0].lower()
    if "assigned to you" in named:
        return "assigned to you"
    if "created by you" in named:
        return "created by you"
    return "everything you can see"


def bound_for(engine: Engine, user_id: str, criteria: str) -> tuple[str, int] | None:
    """The largest this count could legitimately be, and what that figure is."""
    if engine is None or not criteria:
        return None
    scope = _scope_of(criteria)
    try:
        return scope, _figure(str(engine.url), _FIGURES[scope], user_id)
    except Exception:
        # A figure that cannot be computed is not a reason to withhold an answer.
        return None


def warning_for(engine: Engine, user_id: str, criteria: str, count: float | None) -> str | None:
    """A sentence to print beside a count that exceeds the scope it claims, or None.

    Both figures are given, because the contradiction is the useful part: a reader
    with the count and the bound in front of them can see which of the two is wrong
    faster than any explanation could tell them.
    """
    if count is None:
        return None
    bound = bound_for(engine, user_id, criteria)
    if bound is None:
        return None

    scope, limit = bound
    if count <= limit:
        return None

    return (
        f"This number does not add up. It says it counted {scope}, and there are "
        f"{limit:,} of those, but the count is {int(count):,}. Adding a condition can "
        "only remove tasks, never add them, so one of the two is wrong. Do not rely on "
        "it: check it with python -m scripts.db check."
    )
