"""Which date a period question is about.

A task is raised on one date, worked on until another, and has its state changed on a
third, so "in April" can honestly mean any of them. The schema description tells the
model to use StartDate for when a task happened, and the model reads it and then does
something else often enough that the instruction cannot be relied on.

Asked "ايه التاسكات اللى اتعملت في ابريل 2026" the model filtered on the date the state
last changed. The three tasks the question is about were raised on 1 April 2026 and
last changed state in 2023, 2025 and 2025, so an April 2026 window over that column
matched nothing and the answer was 0, for a month with 426 visible tasks raised in it.
A count of nought is the worst shape this fault can take: it reads as a fact about the
person's work rather than as a query looking at the wrong column.

The same reading is needed in the other direction. Two tasks whose work is dated 28
July 2025 were entered into the system on 13 March 2026, eight months later, so a
question about July 2025 answered from any of the row's own timestamps finds neither
of them. Only the date the work is scheduled for puts a task in the period a person
means when they ask about it.

So the column is chosen from the verb, and only when the verb does not choose it:

  finished, completed, closed, خلصت, انجزت      the state date, which is right already
  raised, started, opened, اتعملت, بدأت          StartDate
  nothing that says                              StartDate

The last line is the whole point. "What happened in July 2025" names no verb that
picks a column, and the work that happened then is the work dated then. `vocabulary`
already records that عملت and عملتها mean made rather than finished, which is why
"اتعملت" belongs on the raised side and not the finished one.

Deadlines are left alone. "Due in April" is a question about EndDate and says so.

This runs before the permission scope like every other correction, so it can only ever
move a filter from one date column to another inside what the person may already see.
"""

from __future__ import annotations

import re

from src.sql import date_filter, vocabulary

# Columns that hold when the row was touched rather than when the work was scheduled.
# CreationDate is here for the reason in the docstring: a task entered months after the
# work it records puts the row's birthday in the wrong period.
_NOT_WHEN_THE_WORK_HAPPENED = r"(?:TaskStateDate|LastModificationDate|CreationDate)"

# A comparison between one of those columns and a date literal, with its table
# qualifier if it has one. TaskStateDate lives on Tasks and StartDate on TaskGroups, so
# the qualifier has to be replaced rather than kept: rewriting "t.TaskStateDate" to
# "t.StartDate" names a column that does not exist.
_PERIOD_ON_THE_WRONG_COLUMN = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?" + _NOT_WHEN_THE_WORK_HAPPENED + r"\b",
    re.IGNORECASE,
)

_FINISHING = (
    r"\b(?:finish(?:ed)?|complet(?:e|ed)|closed?|deliver(?:ed)?|done)\b",
    *(re.escape(verb) for verb in vocabulary.ARABIC_COMPLETION_VERBS),
)
_ASKS_ABOUT_FINISHING = re.compile("|".join(_FINISHING), re.IGNORECASE)


def asks_about_finishing(question: str) -> bool:
    """Whether the question's own words pick the completion date."""
    return bool(_ASKS_ABOUT_FINISHING.search(question or ""))


# How the query refers to the task group table, which is where StartDate lives. A query
# that aliases it, "FROM TaskGroups g", cannot then be given "TaskGroups.StartDate":
# that names a table the statement no longer has, and the rewrite would turn a wrong
# answer into a failed one.
_TASK_GROUPS_ALIAS = re.compile(
    r"\b(?:FROM|JOIN)\s+TaskGroups\s+(?:AS\s+)?(?!WHERE|ON|JOIN|GROUP|ORDER|LIMIT)([A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)
_TASK_GROUPS_PRESENT = re.compile(r"\b(?:FROM|JOIN)\s+TaskGroups\b", re.IGNORECASE)


def _how_to_name_start_date(sql: str) -> str | None:
    """`<alias>.StartDate`, or None when the statement cannot reach the column."""
    if not _TASK_GROUPS_PRESENT.search(sql):
        return None
    alias = _TASK_GROUPS_ALIAS.search(sql)
    return f"{alias.group(1)}.StartDate" if alias else "TaskGroups.StartDate"


def correct_period_column(sql: str, question: str) -> tuple[str, str | None]:
    """Move a period filter onto the date the work is scheduled for.

    Only when the question names a period and says nothing about finishing. A query
    that names no period is not a period question, and one whose question asks about
    finishing is already on the right column.
    """
    if not date_filter.names_a_period(question) or asks_about_finishing(question):
        return sql, None
    if not _PERIOD_ON_THE_WRONG_COLUMN.search(sql):
        return sql, None
    start_date = _how_to_name_start_date(sql)
    if start_date is None:
        return sql, None

    moved: list[str] = []

    def onto_start_date(match: re.Match[str]) -> str:
        was = match.group(0)
        moved.append(was.strip())
        return start_date

    rewritten = _PERIOD_ON_THE_WRONG_COLUMN.sub(onto_start_date, sql)
    if not moved:
        return sql, None
    named = ", ".join(sorted(set(moved)))
    return rewritten, (
        f"read the period against when the work is scheduled rather than {named}, "
        f"which is when the row was last touched"
    )
