"""Making sure a join on Tasks excludes the deleted assignment rows.

Every count in this system is meant to exclude deleted rows, the schema says so, and
the criteria line under every number claims it. A query that joins Tasks without a
condition on that table's own IsDeleted column silently breaks the claim, because the
permission scope only carries the condition for TaskGroups.

Found by asking for a breakdown of tasks by state. It reported 81 tasks in the state
"Ended", a state the schema description says is never used. Both are true: no
undeleted task is in it, and 12,142 deleted ones are. The breakdown had joined Tasks
without excluding them, so the count included assignment rows that no longer exist,
under a criteria line reading "deleted rows excluded".

That is the worst shape a fault can take here. The number is wrong, the sentence
beside it says the opposite, and the state it reports is one the documentation calls
impossible, so anybody checking finds a contradiction rather than an error.

Why it is safe. Adding the condition only ever removes rows, and removing rows inside
a permission scope cannot reveal anything. Like the other guards this runs before
`safety.check_query`, so a botched rewrite is rejected rather than run.
"""

from __future__ import annotations

import re

_TASKS_JOIN = re.compile(
    r"\bJOIN\s+Tasks\s+(?:AS\s+)?(?P<alias>(?!ON\b)[A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)
_OUTER_WHERE = re.compile(r"\bWHERE\b", re.IGNORECASE)


def exclude_deleted_task_rows(sql: str) -> tuple[str, str | None]:
    """Add the deleted-row condition for a joined Tasks alias that lacks one.

    Returns the query and, when it changed, a note for the request log. The condition
    goes into the WHERE rather than the ON clause: an inner join that needs widening
    is `unnecessary_join`'s business, and this must not quietly change which rows a
    deliberate join keeps.
    """
    match = _TASKS_JOIN.search(sql)
    if match is None:
        return sql, None

    alias = match.group("alias")
    if re.search(rf"\b{re.escape(alias)}\s*\.\s*IsDeleted\b", sql, re.IGNORECASE):
        return sql, None

    where = _OUTER_WHERE.search(sql, match.end())
    if where is None:
        return sql, None

    condition = f"({alias}.IsDeleted = 0 OR {alias}.IsDeleted IS NULL)"
    rewritten = f"{sql[: where.end()]} {condition} AND{sql[where.end() :]}"
    note = (
        "excluded deleted assignment rows, which the query joined without filtering: "
        "without this the count includes assignments that no longer exist"
    )
    return rewritten, note
