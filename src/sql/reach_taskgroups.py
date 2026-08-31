"""Re-rooting a query that never reaches the table permission lives on.

Permission here is a property of a task group: a person may see one if they created it
or a task inside it is assigned to them. The scoping code applies that by wrapping the
query's TaskGroups reference. A query that never mentions TaskGroups cannot be wrapped,
and is refused, which is the right call: there is no safe way to run it.

Asked "tell me all the states of each task and its count", the model wrote

    FROM TaskStates AS s JOIN Tasks AS t ON s.Id = t.TaskStateId GROUP BY s.Title

which is a perfectly good query against the wrong two tables. It was refused, the
question fell through to the records, and the answer was a list of task numbers pulled
out of chat messages with the sentence "the count of tasks is not specified" at the end.
The same question phrased slightly differently produces a query that does mention
TaskGroups and answers correctly, so the model can do it; it just does not always.

Rather than refuse, the query is re-rooted: the same joins, from TaskGroups outward.
Nothing about what it counts changes, and the result becomes something the permission
scope can wrap, which is the only reason it was refused.

Only this one shape is handled, where Tasks is joined and TaskGroups is absent. A query
that reaches neither is left to be refused, because there is nothing to re-root it on.
"""

from __future__ import annotations

import re

# The whole opening clause: a table, then a join to Tasks, then the condition tying
# them. Captured as one span because the rewrite reuses every part of it.
_ROOTED_ELSEWHERE = re.compile(
    r"\bFROM\s+(?P<table>[A-Za-z_][A-Za-z0-9_]*)\s+(?:AS\s+)?(?P<alias>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s+JOIN\s+Tasks\s+(?:AS\s+)?(?P<tasks>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s+ON\s+(?P<on>.+?)(?=\s+\b(?:JOIN|WHERE|GROUP|ORDER|LIMIT)\b|\s*$)",
    re.IGNORECASE | re.DOTALL,
)
_MENTIONS_TASKGROUPS = re.compile(r"\bTaskGroups\b", re.IGNORECASE)


def reach_the_permission_table(sql: str) -> tuple[str, str | None]:
    """The query rooted at TaskGroups, so the permission scope can be applied."""
    if _MENTIONS_TASKGROUPS.search(sql):
        return sql, None

    match = _ROOTED_ELSEWHERE.search(sql)
    if match is None:
        return sql, None

    table, alias, tasks, on = (
        match.group("table"),
        match.group("alias"),
        match.group("tasks"),
        match.group("on").strip(),
    )
    rebuilt = (
        f"FROM TaskGroups "
        f"JOIN Tasks {tasks} ON {tasks}.TaskGroupId = TaskGroups.Id "
        f"JOIN {table} {alias} ON {on}"
    )
    rewritten = sql[: match.start()] + rebuilt + sql[match.end() :]

    return rewritten, (
        "re-rooted the query at TaskGroups, which it did not mention. Permission is a "
        "property of a task group, so a query that never reaches that table cannot be "
        "limited to the rows this person may see, and would otherwise be refused"
    )
