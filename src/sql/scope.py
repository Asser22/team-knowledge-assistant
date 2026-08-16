"""Adding the permission condition to generated queries.

The condition is added by our code in all cases. Counts only include records the
person may see, so a total never reveals the existence of work outside their
access (Phase 6 Step 5, design doc 13.4).
"""

from __future__ import annotations

import re

from src.permissions.filter import SCOPED_TABLE, sql_permission_condition


class ScopingError(RuntimeError):
    """Raised when the permission condition cannot be safely inserted."""


def add_permission_condition(sql: str, user_id: str) -> str:
    """Return the statement with the permission condition applied.

    The generated query is wrapped rather than edited in place: the model's
    statement becomes a subquery over a permitted-rows view of tasks. Rewriting
    someone else's WHERE clause correctly in every shape of SQL is error prone,
    and this is the one place where being wrong means disclosing data.
    """
    condition = sql_permission_condition(user_id)

    if not re.search(rf"\b{SCOPED_TABLE}\b", sql, re.IGNORECASE):
        raise ScopingError(
            f"generated query does not reference the {SCOPED_TABLE} table, so it cannot be "
            "scoped to the permitted rows; rejecting rather than running it unscoped"
        )

    references = _TASKS_REFERENCE.findall(sql)
    if len(references) != 1:
        # Rewriting several references correctly means tracking scope and alias
        # collisions across arbitrary SQL. Rejecting is safe; a rewrite that misses
        # one reference silently exposes every task in the company through it.
        raise ScopingError(
            f"the generated query references {SCOPED_TABLE} {len(references)} times in FROM "
            "or JOIN clauses. Only a single reference can be scoped reliably, so this query "
            f"is rejected rather than run partly unscoped. Query: {sql[:200]}"
        )

    permitted = f"(SELECT * FROM {SCOPED_TABLE} WHERE {condition})"

    # Only the table reference in a FROM or JOIN clause is replaced, so qualified
    # column references such as tasks.task_id are left alone and still resolve
    # against the alias. An alias the model wrote is preserved, because the rest of
    # the statement refers to the table by it.
    def substitute(match: re.Match[str]) -> str:
        keyword, gap, alias = match.group(1), match.group(2), match.group(3)
        return f"{keyword}{gap}{permitted} AS {alias or SCOPED_TABLE}"

    scoped, substitutions = _TASKS_REFERENCE.subn(substitute, sql, count=1)

    if substitutions != 1:
        raise ScopingError(
            f"could not attach the permission condition to {SCOPED_TABLE} in the generated "
            f"query, so it would run unscoped; rejecting it. Query: {sql[:200]}"
        )

    return scoped


# FROM or JOIN, then the tasks table, then an optional alias. Keywords that can
# legally follow a table name are excluded so they are not mistaken for an alias.
_TASKS_REFERENCE = re.compile(
    rf"(?<![\w.])(from|join)(\s+){SCOPED_TABLE}(?![\w.])"
    r"(?:\s+(?:as\s+)?(?!where\b|group\b|order\b|limit\b|having\b|join\b|on\b|union\b|"
    r"inner\b|left\b|right\b|full\b|cross\b|using\b)([A-Za-z_]\w*))?",
    re.IGNORECASE,
)


def has_permission_condition(sql: str) -> bool:
    """Used by the safety tests to assert scoping happened on the executed SQL."""
    return ":permitted_user_id" in sql
