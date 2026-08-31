"""Correcting a column the model named plausibly and wrongly.

The schema description names every column the model may use, and the model still
invents near neighbours of them. Asked how many tasks they had created, it wrote
`TaskGroups.CreatedBy` on one run and `TaskGroups.CreatorId` on the next, where the
column is `TaskGroupCreatorId`. Both queries failed with "no such column", the count
was refused, and the question fell through to searching prose, which reported that the
records do not contain the number.

This got worse as the description got longer. Every rule added to it was added because
the model broke a rule, and the cost of that is a prompt the model tracks less
reliably: the column names are the part it started dropping first.

Failing loudly is the right behaviour and it is not enough. The name is wrong in a way
that is obvious to anybody who has read the schema once, the mapping is small and
fixed, and getting it right is not something worth a second round trip to a model.

Only exact, unambiguous aliases are mapped. A name that means nothing here is left to
fail, because a guess would turn a query that refuses into one that answers the wrong
question.
"""

from __future__ import annotations

import re

# Each plausible wrong name against the column it can only mean. Every entry here was
# produced by the model on a real question, or is the obvious sibling of one that was.
_ALIASES = {
    # who raised the task
    "createdby": "TaskGroupCreatorId",
    "creatorid": "TaskGroupCreatorId",
    "createdbyid": "TaskGroupCreatorId",
    "createdbyuserid": "TaskGroupCreatorId",
    "createduserid": "TaskGroupCreatorId",
    "taskcreatorid": "TaskGroupCreatorId",
    "creator": "TaskGroupCreatorId",
    "ownerid": "TaskGroupCreatorId",
    # who the work is assigned to
    "assignedto": "AssigneeId",
    "assignedtoid": "AssigneeId",
    "assigneduserid": "AssigneeId",
    "assigneeuserid": "AssigneeId",
    "assignee": "AssigneeId",
    # which state. "StateId" is the one the model reaches for when it writes the join
    # itself rather than copying a worked example, and the query then fails outright.
    "stateid": "TaskStateId",
    "statusid": "TaskStateId",
    "taskstatusid": "TaskStateId",
    # when the state last changed
    "completeddate": "TaskStateDate",
    "completiondate": "TaskStateDate",
    "closeddate": "TaskStateDate",
    "statedate": "TaskStateDate",
    "statuschangedate": "TaskStateDate",
    # when the task was raised. Asked for the name of the last task they created, the
    # model wrote ORDER BY TaskGroups.CreatedAt, the query failed with "no such
    # column", and a question the database answers in one line came back as "the
    # records do not contain the name of the last task you have created".
    "createdat": "CreationDate",
    "createddate": "CreationDate",
    "createdon": "CreationDate",
    "datecreated": "CreationDate",
    # the task's own dates
    "duedate": "EndDate",
    "deadline": "EndDate",
    "startdatetime": "StartDate",
}

# A column reference, optionally qualified by a table or alias.
_COLUMN = re.compile(
    r"(?P<qualifier>\b[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)\b"
)

# Words that are never column references however they look: keywords, the tables
# themselves, and the bind parameter.
_NOT_A_COLUMN = frozenset(
    (
        "select",
        "from",
        "where",
        "join",
        "left",
        "inner",
        "outer",
        "on",
        "and",
        "or",
        "not",
        "in",
        "is",
        "null",
        "as",
        "count",
        "distinct",
        "sum",
        "avg",
        "min",
        "max",
        "case",
        "when",
        "then",
        "else",
        "end",
        "group",
        "by",
        "order",
        "having",
        "limit",
        "asc",
        "desc",
        "like",
        "between",
        "exists",
        "round",
        "cast",
        "integer",
        "julianday",
        "nullif",
        "coalesce",
        "taskgroups",
        "tasks",
        "taskstates",
        "taskgroupreporters",
        "permitted_user_id",
    )
)


def correct_column_names(sql: str) -> tuple[str, str | None]:
    """Rewrite a column named plausibly and wrongly to the one it can only mean.

    Returns the query and, when anything changed, a note for the request log.
    """
    changed: list[str] = []

    def one(match: re.Match[str]) -> str:
        name = match.group("name")
        if name.lower() in _NOT_A_COLUMN:
            return match.group(0)
        correct = _ALIASES.get(name.lower())
        if correct is None or correct == name:
            return match.group(0)
        changed.append(f"{name} to {correct}")
        return f"{match.group('qualifier') or ''}{correct}"

    rewritten = _COLUMN.sub(one, sql)
    if not changed:
        return sql, None

    note = (
        "corrected the column name " + "; ".join(dict.fromkeys(changed)) + ", which is "
        "what this schema calls it. The query would otherwise have failed outright"
    )
    return rewritten, note
