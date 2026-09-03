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

import re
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


def is_a_count(column: str) -> bool:
    """Whether a returned column holds a count rather than an identifier.

    The bound below is arithmetic about counts: no condition can produce more rows than
    the scope it is applied to. An identifier is not a count and obeys no such rule. A
    task numbered 105,076 in a database of 5,644 visible task groups is perfectly
    ordinary, and asked for the last task they completed, somebody was shown their
    answer under a warning that it did not add up and should not be relied on.

    A bare column reference whose name ends in Id is an identifier. An aggregate is not,
    even though `COUNT(DISTINCT TaskGroups.Id)` also ends in Id, which is why the
    parenthesis is checked before the suffix.
    """
    name = (column or "").strip()
    if "(" in name:
        return True
    return not name.rsplit(".", 1)[-1].lower().endswith("id")


def countable_figure(rows: list) -> float | None:
    """The single figure a row holds, when that figure is a count.

    `CountingResult.single_number` answers a different question, "did the query return
    one number", and is used where any number will do. This one is for the checks that
    reason about how large a count may be.
    """
    if len(rows) != 1 or len(rows[0]) != 1:
        return None
    ((column, value),) = rows[0].items()
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return float(value) if is_a_count(column) else None


def every_figure_checked(engine: Engine, user_id: str, rows: list) -> str | None:
    """A row of several figures, each checked against everything the person can see.

    `warning_for` reads one number, because for years every counting answer was one
    number. Asked four things at once, the answer came back as four columns and the
    check read none of them: somebody who can see 622 task groups was told they had
    completed 10,379 of them, and nothing said otherwise.

    The bound is the same arithmetic as always. No condition can produce more rows than
    the scope it is applied to, so any figure larger than everything the person can see
    is wrong whatever produced it, and a figure that large is worth stopping on however
    many others sit beside it.
    """
    if len(rows) != 1:
        return None

    try:
        visible = _figure(str(engine.url), _FIGURES["everything you can see"], user_id)
    except Exception:
        return None
    if not visible:
        return None

    impossible = [
        (name, value)
        for name, value in rows[0].items()
        if isinstance(value, int)
        and not isinstance(value, bool)
        and value > visible
        and is_a_count(name)
    ]
    if not impossible:
        return None

    named = "; ".join(f"{name} says {value:,}" for name, value in impossible)
    return (
        f"These numbers do not add up. You can see {visible:,} task groups in total, "
        f"and {named}. A condition can only remove task groups, never add them, so any "
        f"figure above {visible:,} is wrong. Do not rely on this answer: check it with "
        f"python -m scripts.db check."
    )


# The three columns a period question can be about, and what each one means. A task is
# raised on one date, worked on until another, and finished on a third; "in April" can
# honestly mean any of them.
# Each column with the table it belongs to, because swapping one for another has to
# swap the qualifier too: TaskStateDate is on Tasks and the other two are on TaskGroups,
# so rewriting "t.TaskStateDate" to "t.StartDate" names a column that does not exist.
_DATE_COLUMNS = {
    "TaskStateDate": ("t.TaskStateDate", "when a task last changed state"),
    "StartDate": ("TaskGroups.StartDate", "when a task was raised"),
    "EndDate": ("TaskGroups.EndDate", "when a task was due"),
}

_DATE_PREDICATE = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(TaskStateDate|StartDate|EndDate)\s*(?:>=|<=|<|>|=)",
    re.IGNORECASE,
)


def zero_that_depends_on_the_column(engine: Engine, sql: str, user_id: str, count) -> str | None:
    """A count of nothing over a period, where another date column has rows in it.

    Asked which tasks were done in April 2026, the answer was 0. There are 426 raised
    that month; the query had filtered on when a task last changed state, and nothing
    changed state in April. The count is correct for the question the query asked and
    is not the answer to the question that was put.

    Zero is the answer nobody checks. Every other number invites comparison with what
    the person already knows, and zero reads as settled: there were none. So when a
    period returns nothing and the same period on another column returns something,
    both are shown, and which one was meant is left to the person who asked.

    No column is forced. "How many did I finish in 2021" is 115 by the state date and
    119 by the start date, and the state date is right there, so a rule preferring
    either would be wrong half the time.
    """
    if count is None or count != 0:
        return None

    used = {match.group(1) for match in _DATE_PREDICATE.finditer(sql)}
    if len(used) != 1:
        return None
    column = used.pop()

    others = []
    for alternative in _DATE_COLUMNS:
        if alternative.lower() == column.lower():
            continue
        qualified = _DATE_COLUMNS[alternative][0]
        swapped = _DATE_PREDICATE.sub(
            lambda m, into=qualified: m.group(0).replace(
                m.group(0).rsplit(m.group(1))[0] + m.group(1), into
            ),
            sql,
        )
        try:
            with engine.connect() as connection:
                found = connection.execute(text(swapped), {"permitted_user_id": user_id}).scalar()
        except Exception:
            continue
        if isinstance(found, int) and found > 0:
            others.append((alternative, found))

    if not others:
        return None

    said = "; ".join(f"{found:,} by {_DATE_COLUMNS[name][1]}" for name, found in others)
    return (
        f"Nothing matched, and that depends on which date was used. This counted by "
        f"{_DATE_COLUMNS[column][1]}, and the same period holds {said}. If you meant one "
        f"of those, say so and ask again."
    )


def overlap_note(engine: Engine, user_id: str, criteria: str, rows: list) -> str | None:
    """A note for a breakdown whose parts add up to more than the whole.

    Asked for the count of every status, the answer came back as Completed 2,272,
    In Progress 7, New 19, Rejected 46, for somebody who can see 2,277 task groups.
    Those add to 2,344. Nothing there is wrong: a task group holds many tasks and they
    need not share a state, so a group with one finished task and one new one belongs
    honestly in both rows.

    What is wrong is that it reads as a division of the whole. Four numbers under a
    heading look like parts of one thing, and a person who adds them and gets more than
    their own total has been misled by the shape of the answer rather than by any
    figure in it.

    So the figures stay and the shape is explained. Saying it only when the sum
    actually exceeds the scope keeps it off the ordinary breakdowns where the parts do
    add up, which are most of them.
    """
    if len(rows) < 2:
        return None

    counts = []
    for row in rows:
        numbers = [
            v for v in row.values() if isinstance(v, (int, float)) and not isinstance(v, bool)
        ]
        if len(numbers) != 1:
            return None  # not a plain breakdown of one figure per row
        counts.append(numbers[0])

    total = sum(counts)
    try:
        visible = _figure(str(engine.url), _FIGURES["everything you can see"], user_id)
    except Exception:
        return None
    if not visible or total <= visible:
        return None

    return (
        f"These add up to {int(total):,}, which is more than the {visible:,} task groups "
        f"you can see. That is not an error in any of them: a task group holds several "
        f"tasks and they need not share a state, so a group with one finished task and "
        f"one still open is counted in both rows. Read them as overlapping groups, not "
        f"as parts of a whole."
    )
