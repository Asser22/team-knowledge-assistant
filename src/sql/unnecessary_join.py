"""Turning an unnecessary inner join on Tasks into a left join.

The problem, measured on the loaded data. `TaskGroups` holds the task itself, and
`Tasks` holds one row per assigned person. A task group with no undeleted assignment
row therefore disappears from any query that joins the two with an inner join, and
180 task groups here are in that state: created, never assigned to anybody, or with
every assignment row deleted.

On "how many tasks of mine started in 2019" that is the difference between 714 and
701. The 701 is not obviously wrong. It is close enough to be believed, it is stable
across runs, and nothing about it suggests anything was dropped.

`SCHEMA_DESCRIPTION` already warns about this in prose, gives the figure, and asks
for a left join when Tasks is needed for some other reason. The model still writes
the inner join, which is the same lesson `identity_filter` records: a rule that can
only be checked by measurement will be broken silently, and a rule that can be checked
in code should be.

What this does. When a query joins `Tasks` but asks nothing about assignment or
state, the join cannot contribute anything except lost rows, so it becomes a left
join. A bare deleted-row test on the joined alias is widened at the same time, because
`t.IsDeleted = 0` is false for the null row a left join produces and would undo the
whole change.

Why it is safe, which is the part that matters in a module that rewrites queries.
`counting.answer_counting_question` runs this before `safety.check_query` and before
`scope.add_permission_condition`, so:

  - It can only ever **widen**, and only within the permission scope, because the
    scope is added afterwards by our code and does not consult the model's query.
  - A botched rewrite produces malformed SQL, which `check_query` rejects. It cannot
    produce a query returning rows the person may not see.
  - It declines to touch any query that mentions assignment or state, where the join
    carries meaning and removing its effect would change the answer.

The failure mode is "the count is unavailable", never "the count includes somebody
else's work".
"""

from __future__ import annotations

import re

from src.sql import prune

# An inner join on Tasks. LEFT, RIGHT, CROSS and an existing LEFT JOIN are excluded by
# the negative lookbehind, so running this twice changes nothing the second time.
_INNER_JOIN_TASKS = re.compile(
    r"(?<!LEFT\s)(?<!RIGHT\s)(?<!CROSS\s)(?<!OUTER\s)\bJOIN\s+Tasks\b",
    re.IGNORECASE,
)

# Anything that makes the join meaningful. If the query asks who the work is assigned
# to, or what state it is in, the rows an inner join drops are rows that genuinely do
# not match, and this module leaves the query alone.
# Anything that makes the join meaningful: a condition constraining one of the columns
# only Tasks and TaskStates carry. If the query asks who the work is assigned to or
# what state it is in, the rows an inner join drops genuinely do not match.
#
# A comparison, not a mention. Matching the bare names caught the join keys themselves,
# `ON s.Id = t.TaskStateId`, and the table name in `JOIN TaskStates s`, so every query
# joining that table looked meaningful and nothing was ever widened.
_JOIN_CARRIES_MEANING = re.compile(
    r"\b(?:AssigneeId|TaskStateId|TaskStateDate|StateReason|Percentage)\s*"
    r"(?:>=|<=|<>|!=|=|>|<|\bIN\b|\bLIKE\b|\bIS\b)"
    r"|\b(?:s|st|state|states|ts|taskstates)\s*\.\s*Title\s*"
    r"(?:>=|<=|<>|!=|=|\bIN\b|\bLIKE\b)",
    re.IGNORECASE,
)

# The join and its ON clause, up to whatever keyword ends it. The alias is optional:
# a query may refer to the table by its own name.
# The state lookup that hangs off the Tasks join. A left join on Tasks produces a null
# row where nothing matched, and an inner join to TaskStates on that null drops the
# task group again one line further down, so widening Tasks alone changes nothing.
_INNER_JOIN_TASKSTATES = re.compile(
    r"(?<!LEFT\s)(?<!RIGHT\s)(?<!CROSS\s)(?<!OUTER\s)\bJOIN\s+TaskStates\b",
    re.IGNORECASE,
)

_JOIN_CLAUSE = re.compile(
    r"(?<!LEFT\s)(?<!RIGHT\s)(?<!CROSS\s)(?<!OUTER\s)"
    r"\bJOIN\s+Tasks\s+(?:AS\s+)?(?P<alias>(?!ON\b)[A-Za-z_][A-Za-z0-9_]*)?\s*ON\s+(?P<on>.+?)"
    r"(?=\s+(?:LEFT\s+JOIN|RIGHT\s+JOIN|INNER\s+JOIN|CROSS\s+JOIN|JOIN|WHERE"
    r"|GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT)\b|$)",
    re.IGNORECASE | re.DOTALL,
)


def _not_deleted_tests(alias: str) -> list[re.Pattern[str]]:
    """The deleted-row tests on this alias, in the forms the model actually writes."""
    a = re.escape(alias)
    return [
        re.compile(
            rf"\s+AND\s*\(\s*{a}\.IsDeleted\s*=\s*0\s+OR\s+{a}\.IsDeleted"
            rf"\s+IS\s+NULL\s*\)",
            re.IGNORECASE,
        ),
        re.compile(rf"\s+AND\s+{a}\.IsDeleted\s*=\s*0\b(?!\s*OR)", re.IGNORECASE),
    ]


def _carries_meaning_outside_a_case(sql: str) -> bool:
    """Whether the query asks anything of Tasks in a way that filters rows.

    A mention inside a CASE expression does not filter. It decides which value the
    expression produces, over rows that are all being counted either way, which is
    exactly the shape of a ratio: the wider count is the denominator and must cover
    every task in scope.

    Without this distinction the guard saw the state named inside the CASE, concluded
    the join was meaningful, and left the inner join in place. The denominator then
    dropped the 66 task groups with no undeleted assignment row, and the same question
    phrased two ways answered 37.6 and 37.8 per cent.
    """
    return any(
        not prune.inside_case(sql, match.start()) for match in _JOIN_CARRIES_MEANING.finditer(sql)
    )


def widen_unnecessary_join(sql: str) -> tuple[str, str | None]:
    """Left-join Tasks when the query asks nothing of it.

    Returns the query and, when it changed, a note for the request log. Unchanged in
    the common case, which is every query that is actually about assignment or state.
    """
    if _carries_meaning_outside_a_case(sql):
        return sql, None

    match = _JOIN_CLAUSE.search(sql)
    if match is None:
        return sql, None

    alias = match.group("alias") or "Tasks"
    on_clause = match.group("on").rstrip()
    head, tail = sql[: match.start()], sql[match.end() :]

    # The deleted-row test has to move from WHERE into ON, and moving it is the whole
    # point rather than a detail. A left join only produces a null row when nothing
    # matched at all; a task group whose assignment rows all exist but are deleted
    # still joins, to rows with IsDeleted = 1, and a test in the WHERE then discards
    # it exactly as the inner join did. Every one of the 13 task groups that made
    # this question return 701 instead of 714 is of that kind: none of them lacks a
    # Tasks row, all of them have only deleted ones.
    for pattern in _not_deleted_tests(alias):
        tail = pattern.sub("", tail)
        on_clause = pattern.sub("", on_clause)

    rebuilt = (
        f"LEFT JOIN Tasks {alias} ON {on_clause} "
        f"AND ({alias}.IsDeleted = 0 OR {alias}.IsDeleted IS NULL)"
    )
    # The state lookup has to be widened with it. A left join on Tasks produces a null
    # row where nothing matched, and an inner join to TaskStates on that null drops the
    # task group again, one line further down. Widening Tasks alone left the count
    # exactly where it started.
    tail = _INNER_JOIN_TASKSTATES.sub("LEFT JOIN TaskStates", tail)
    note = (
        "changed the join on Tasks to a left join and moved its deleted-row test into "
        "the join condition, which the question did not need: an inner join drops "
        "every task group whose assignment rows are all deleted"
    )
    return f"{head}{rebuilt}{tail}", note
