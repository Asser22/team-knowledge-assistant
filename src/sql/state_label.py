"""The state, labelled as the state rather than as the title.

Asked "is task 104730 finished", the answer came back as

    Id: 104730
    Title: Completed

The task is called "بطاقه ضريبيه مليسه". "Completed" is its state, selected as
`s.Title` from TaskStates and shown under the column's own name, which happens to be the
same word the task's own name uses. The answer is right and reads as though the system
does not know what the task is called.

The schema description already asks for this: "Always write `s.Title AS State` when you
select it, and `TaskGroups.Title` for the task's own name." The model reads that and
selects it bare often enough that the instruction cannot be relied on, which is what the
corrections are for.

Only a bare selected column is touched. A state named anywhere else is part of an
expression rather than a heading, and renaming it there breaks the statement: the first
version of this substituted inside the select list wherever it matched and turned

    SUM(CASE WHEN s.Title <> 'Completed' THEN 1 ELSE 0 END)

into `CASE WHEN s.Title AS State <> ...`, which does not parse. The query failed, the
question fell through to searching prose, and "what proportion of my tasks are still
open" came back as "the records do not contain information about that". The regression
suite caught it. So each item in the select list is now considered whole, and an item is
renamed only when the entire item is the column.
"""

from __future__ import annotations

import re

# The select list, which is everything between SELECT and the FROM that closes it. A
# subquery's own FROM would end it early, and that is the safe direction: a select list
# read too short is one this leaves alone.
_SELECT_LIST = re.compile(
    r"(?P<lead>\bSELECT\b\s+(?:DISTINCT\s+)?)(?P<list>.*?)(?P<tail>\s+\bFROM\b)",
    re.IGNORECASE | re.DOTALL,
)


def _split_on_top_level_commas(select_list: str) -> list[str]:
    """The select list as its items, ignoring commas inside brackets."""
    items, depth, current = [], 0, []
    for char in select_list:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    items.append("".join(current))
    return items


def _is_exactly_the_state(item: str, alias: str) -> bool:
    """Whether the whole item is that alias's Title column and nothing else."""
    return re.fullmatch(rf"\s*{re.escape(alias)}\s*\.\s*Title\s*", item, re.IGNORECASE) is not None


_TASK_STATES_ALIAS = re.compile(
    r"\bJOIN\s+TaskStates\s+(?:AS\s+)?(?!ON\b)(?P<alias>[A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)


def name_the_state(sql: str) -> tuple[str, str | None]:
    """Give a selected state column the name State, so it is not read as the title."""
    aliases = {m.group("alias") for m in _TASK_STATES_ALIAS.finditer(sql or "")}
    if not aliases:
        return sql, None

    selects = _SELECT_LIST.search(sql)
    if selects is None:
        return sql, None

    named: list[str] = []
    items = _split_on_top_level_commas(selects.group("list"))
    for index, item in enumerate(items):
        for alias in sorted(aliases):
            if _is_exactly_the_state(item, alias):
                items[index] = f" {alias}.Title AS State"
                named.append(f"{alias}.Title")
                break
    select_list = ",".join(items)
    if not named:
        return sql, None

    rewritten = sql[: selects.start("list")] + select_list + sql[selects.end("list") :]
    return rewritten, (
        f"named {', '.join(named)} as State, which is what it holds; unnamed it is "
        f"shown under the heading Title and read as the task's own name"
    )
