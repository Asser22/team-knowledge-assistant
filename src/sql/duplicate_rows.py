"""Making a listed row appear once, so a list agrees with the count of the same thing.

`Tasks` holds one row per assigned person, so joining it multiplies a task group by
the number of people on it. Every count in this system already allows for that by
counting `DISTINCT TaskGroups.Id`. A query that lists tasks rather than counting them
had no such rule, and the model does not add one.

Asked to list the tasks they had completed, somebody with 237 of them received 240
rows, with several titles appearing twice. Both numbers came from the same data and
the same permission scope, and they disagreed, because one deduplicated and the other
did not. That is the failure this whole file exists to prevent: not a wrong answer,
two answers to the same question that cannot both be right.

Why it is safe. DISTINCT removes duplicate rows and can do nothing else. It cannot
add a row, reach outside the permission scope, or change which records match, so the
worst case is a query that was already correct staying correct. Like the other guards
it runs before `safety.check_query`, so a botched rewrite is rejected rather than run.
"""

from __future__ import annotations

import re

# A plain projection: something other than an aggregate, and not already deduplicated.
_PLAIN_SELECT = re.compile(r"^\s*SELECT\s+(?!DISTINCT\b|ALL\b)", re.IGNORECASE)

# The aggregates that make DISTINCT meaningless or actively wrong. COUNT(DISTINCT x)
# already handles its own duplicates, and adding row-level DISTINCT to a query with a
# GROUP BY changes what the groups contain.
_AGGREGATE = re.compile(r"\b(?:COUNT|SUM|AVG|MIN|MAX|GROUP\s+BY)\b", re.IGNORECASE)

# The join that causes the duplication. Without it there is nothing to deduplicate,
# and a DISTINCT that changes nothing is noise in a query somebody has to read.
_MULTIPLYING_JOIN = re.compile(r"\bJOIN\s+Tasks\b", re.IGNORECASE)


def deduplicate_rows(sql: str) -> tuple[str, str | None]:
    """Add DISTINCT to a listing query that joins Tasks.

    Returns the query and, when it changed, a note for the request log.
    """
    if _AGGREGATE.search(sql) or not _MULTIPLYING_JOIN.search(sql):
        return sql, None
    if not _PLAIN_SELECT.match(sql):
        return sql, None

    # DISTINCT applies to the columns projected, not to the task, so adding it to
    # "SELECT Title, StartDate" merges two different tasks that happen to share a
    # title and a day. On the question that prompted this, that turned 240 rows into
    # 232 where the count was 237: nearer, still disagreeing, and now wrong in the
    # opposite direction. The task's identifier goes into the projection so DISTINCT
    # separates by task, which is also the thing a person needs in order to look one
    # of them up.
    projection = "SELECT DISTINCT "
    if not _SELECTS_TASK_ID.search(sql):
        projection = "SELECT DISTINCT TaskGroups.Id, "

    rewritten = _PLAIN_SELECT.sub(projection, sql, count=1)
    note = (
        "listed each task once, identified by its task number. Joining Tasks repeats "
        "a task group per assigned person, so without this the list does not match "
        "the count of the same thing"
    )
    return rewritten, note


# Whether the task's identifier is already being selected, in any of the spellings the
# model uses for it. Checked against the projection alone: TaskGroups.Id appears in
# every join condition and in the permission scope, so searching the whole statement
# would always match.
_SELECTS_TASK_ID = re.compile(
    r"^\s*SELECT\s+(?:DISTINCT\s+)?(?:[^;]*?\b(?:TaskGroups|g)\s*\.\s*Id\b)"
    r"(?=[^;]*?\bFROM\b)",
    re.IGNORECASE,
)
