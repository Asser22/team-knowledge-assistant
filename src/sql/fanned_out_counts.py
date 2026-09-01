"""Counting task groups in every column, not rows in some of them.

Asked how many tasks are visible, assigned, completed and created, all in one question,
the model wrote a query whose first column counts task groups and whose other three
count joined rows:

    SELECT COUNT(DISTINCT TaskGroups.Id) AS VisibleTasks,
           SUM(CASE WHEN Tasks.AssigneeId = :permitted_user_id THEN 1 ELSE 0 END) ...

A task group holds many tasks, so joining Tasks multiplies every group by the number of
rows hanging off it. The first column is protected by DISTINCT and the rest are not, and
the answer came back saying somebody who can see 622 task groups had completed 10,379 of
them. Four figures under one heading, one of them right.

The unit is the task group everywhere else in this system, which is what makes the
numbers comparable across questions. This rewrites the counted rows into counted groups
so that every column in a row means the same thing.

It fires only where the fan out is real: a query that never joins Tasks cannot multiply
anything, and its sums are already counting the rows somebody asked about.
"""

from __future__ import annotations

import re

# SUM(CASE WHEN <condition> THEN 1 ELSE 0 END), which is the shape that counts rows.
# The condition is taken verbatim, so whatever it tests keeps testing it.
_SUMMED_CASE = re.compile(
    r"SUM\s*\(\s*CASE\s+WHEN\s+(?P<condition>.+?)\s+THEN\s+1\s+ELSE\s+0\s+END\s*\)",
    re.IGNORECASE | re.DOTALL,
)

# Whether rows can multiply at all. Without a join to Tasks there is one row per task
# group and a sum over rows is a count of groups already.
_JOINS_TASKS = re.compile(r"\bJOIN\s+Tasks\b", re.IGNORECASE)


def count_groups_not_rows(sql: str) -> tuple[str, str | None]:
    """The query with every counted column counting task groups."""
    if not _JOINS_TASKS.search(sql) or not _SUMMED_CASE.search(sql):
        return sql, None

    rewritten = _SUMMED_CASE.sub(
        lambda m: f"COUNT(DISTINCT CASE WHEN {m.group('condition')} THEN TaskGroups.Id END)",
        sql,
    )
    return rewritten, (
        "counted task groups rather than joined rows in every column: a task group "
        "holds many tasks, so a sum over the joined rows multiplies each group by how "
        "many it has"
    )
