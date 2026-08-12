"""Safety controls for the counting path, Phase 6 Step 4 and design doc 10.3.

The AI writes database queries, so every generated statement is checked by our
own code before it runs. All of these controls are enforced here, not by
instructions given to the model.
"""

from __future__ import annotations

import re

from src import config


class UnsafeQueryError(ValueError):
    """Raised when a generated statement fails any safety check. Never bypassed."""


_FORBIDDEN_KEYWORDS = [
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "truncate",
    "create",
    "grant",
    "revoke",
    "merge",
    "replace",
    "call",
    "execute",
    "exec",
    "copy",
    "vacuum",
    "attach",
    "detach",
    "pragma",
    "into",
]

_COMMENT_PATTERN = re.compile(r"(--[^\n]*|/\*.*?\*/)", re.DOTALL)


def strip_comments(sql: str) -> str:
    """Comments can hide a second statement, so they are removed before checking."""
    return _COMMENT_PATTERN.sub(" ", sql)


def check_query(sql: str, allowed_tables: list[str] | None = None) -> str:
    """Validate a generated statement. Returns the normalised SQL or raises.

    Anything other than a single read is rejected.
    """
    if not sql or not sql.strip():
        raise UnsafeQueryError("empty query")

    cleaned = strip_comments(sql).strip()
    cleaned = cleaned.rstrip(";").strip()

    if not cleaned:
        raise UnsafeQueryError("query contains no statement after removing comments")

    # One statement only. A remaining semicolon means a second statement follows.
    if ";" in cleaned:
        raise UnsafeQueryError("multiple statements are not allowed")

    lowered = cleaned.lower()

    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise UnsafeQueryError(f"only SELECT statements are allowed, got: {cleaned[:40]}")

    for keyword in _FORBIDDEN_KEYWORDS:
        if re.search(rf"(?<![\w]){keyword}(?![\w])", lowered):
            raise UnsafeQueryError(f"forbidden keyword in query: {keyword}")

    allowed = allowed_tables or config.get("sql", "allowed_tables", default=[])
    referenced = referenced_tables(cleaned)
    disallowed = [t for t in referenced if t not in {a.lower() for a in allowed}]
    if disallowed:
        raise UnsafeQueryError(
            f"query references tables outside the allow list: {', '.join(sorted(disallowed))}"
        )

    return cleaned


def referenced_tables(sql: str) -> set[str]:
    """Table names appearing after FROM or JOIN."""
    return {
        match.group(2).lower().strip('"')
        for match in re.finditer(r"\b(from|join)\s+([A-Za-z_][A-Za-z0-9_.\"]*)", sql, re.IGNORECASE)
    }


def apply_row_limit(sql: str, row_limit: int | None = None) -> str:
    """Add a row limit if the statement does not already have one."""
    limit = row_limit or config.get("sql", "row_limit", default=1000)
    if re.search(r"\blimit\s+\d+", sql, re.IGNORECASE):
        return sql
    return f"{sql} LIMIT {limit}"
