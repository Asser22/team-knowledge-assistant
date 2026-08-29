"""Making "overdue" mean the same thing in every question that uses it.

Asked "how many of my tasks are overdue", the system answers 718: a deadline in the
past and the work not finished. Asked "what percentage of my tasks are overdue", it
answered 99.9 percent, 872 of 873, because that query compared the deadline and said
nothing about state, so every task whose deadline had passed counted whether it was
finished or not.

Both numbers are defensible readings of the SQL that produced them. Only one of them is
what the word means, and having both on offer is worse than having either: a person who
asks the question twice, in two shapes, is told two different things about the same
work, and nothing on screen explains the difference.

The worked examples define it once, with the state condition in them. This applies the
same definition to the queries that leave it out. It fires only when the query has no
state condition at all, so the direct question, which already carries one, is untouched.

The condition is added as a subquery rather than a join because the omission shows up
inside `CASE WHEN`, where there is no join to add: the shape that drops the state is
exactly the shape that cannot easily have it put back the usual way.
"""

from __future__ import annotations

import re

from src.router import question_text

_ASKS_ABOUT_OVERDUE = re.compile(
    r"\boverdue\b|\blate\b|\bpast\s+due\b|\bmissed\s+the\s+deadline\b"
    r"|متاخر|متاخره|متأخر|متأخرة|فات\s*موعد",
    re.IGNORECASE | re.UNICODE,
)

# A deadline compared against a written date. By the time this runs the computed dates
# are already literals, which is why only a quoted value is matched here.
_DEADLINE = re.compile(
    r"(?P<condition>(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?EndDate\s*<\s*'[^']*')",
    re.IGNORECASE,
)

# Any mention of state at all. Deliberately broad: this decides whether to leave the
# query alone, and leaving it alone is the safe outcome.
_MENTIONS_STATE = re.compile(r"TaskStates|TaskStateId|\bs\s*\.\s*Title|\bTitle\s*(?:<>|!=|=)", re.I)

_NOT_FINISHED = (
    "TaskGroups.Id NOT IN (SELECT t_done.TaskGroupId FROM Tasks t_done "
    "JOIN TaskStates s_done ON s_done.Id = t_done.TaskStateId "
    "WHERE s_done.Title = 'Completed')"
)


def require_unfinished(sql: str, question: str) -> tuple[str, str | None]:
    """The query with overdue meaning unfinished as well as past its deadline."""
    if not _ASKS_ABOUT_OVERDUE.search(question_text.for_matching(question)):
        return sql, None
    if _MENTIONS_STATE.search(sql):
        return sql, None
    if not _DEADLINE.search(sql):
        return sql, None

    rewritten = _DEADLINE.sub(lambda m: f"({m.group('condition')} AND {_NOT_FINISHED})", sql)
    return rewritten, (
        "overdue means the deadline has passed and the work is not finished; this "
        "query compared only the deadline, which counts completed work as overdue"
    )
