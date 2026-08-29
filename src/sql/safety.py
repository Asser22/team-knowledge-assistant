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


class AnotherPersonError(UnsafeQueryError):
    """The query names somebody other than the person asking.

    Kept separate from the other failures because it is the only one with an answer
    worth giving. The rest mean the model wrote something malformed and the honest
    response is that the count is unavailable. This one means a real question was
    asked about a real colleague, and the person deserves to be told why they are not
    getting an answer rather than watching the system appear to break.
    """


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
    # Functions rather than statements. None of these exists in the driver this runs
    # on, so each currently fails with "no such function", which is the driver's
    # default protecting us rather than a decision anybody made. load_extension is the
    # serious one: it loads native code, and it is one connection flag away from
    # working. Named here so the refusal is ours and stays true if the driver changes.
    "load_extension",
    "writefile",
    "readfile",
    "edit",
    "fts3_tokenizer",
]

_COMMENT_PATTERN = re.compile(r"(--[^\n]*|/\*.*?\*/)", re.DOTALL)

# An identity column tested against the parameter this system fills with the asker's
# own number. The comparison cannot disclose anybody: either the row belongs to the
# person asking or it does not, and the output is whatever the surrounding expression
# counts. Removed before the projection is inspected, so that the check that follows
# sees only identities whose values would actually be shown.
_COMPARED_TO_THE_ASKER = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
    r"(?:AssigneeId|TaskGroupCreatorId|CreatorId|AuthorId|DeleterUserId|UserId)"
    r"\s*(?:=|==)\s*:permitted_user_id",
    re.IGNORECASE,
)

# A model told not to write user filtering sometimes writes it anyway, leaving a
# placeholder where the identity would go: "WHERE TaskGroupCreatorId = [user_id]".
# Two real counting questions failed this way. The database rejected them, which is
# the lucky outcome: a placeholder that happened to name a real column would have
# executed and answered a different question than the one asked. Identity is
# substituted by src/permissions/filter.py and never written by the model, so any
# placeholder left in a generated statement means the statement is wrong.
# :name is excluded deliberately: that is the bound-parameter form our own scoping
# adds, and it is filled in at execution.
_UNFILLED_PLACEHOLDER = re.compile(
    r"\[\s*\w+\s*\]"  # [user_id]
    r"|\{\{?\s*\w+\s*\}?\}"  # {user_id} or {{user_id}}
    r"|<\s*\w+\s*>"  # <user_id>
    r"|(?<!\w)(?:your_user_id|current_user_id)(?!\w)"  # named, not bracketed
    # Any bind parameter other than the one our code fills in. The model invented
    # :join_date on "how many tasks did I complete before I joined the company", and
    # nothing supplies it, so the request raised out of the driver instead of
    # answering: a stack trace where an explanation belongs. Only :permitted_user_id
    # is ever bound, so any other name is a placeholder nobody will fill.
    r"|(?<!\w):(?!permitted_user_id\b)[A-Za-z_]\w*",
    re.IGNORECASE,
)

# Literals are removed before the placeholder check so that content merely shaped
# like a placeholder, a title matching '%[draft]%', is not mistaken for one.
_STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")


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

    if placeholder := _UNFILLED_PLACEHOLDER.search(_STRING_LITERAL.sub("''", cleaned)):
        raise UnsafeQueryError(
            f"query contains an unfilled placeholder: {placeholder.group(0)}. "
            "Identity is added by our code, never written by the model"
        )

    _reject_other_identities(cleaned)
    _reject_selecting_identities(cleaned)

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


# Columns that hold a person. A comparison against any of these decides whose work is
# counted, so the only value allowed is the bind parameter our own code fills in.
_IDENTITY_COLUMNS = (
    "AssigneeId",
    "TaskGroupCreatorId",
    "ReporterId",
    "DeleterUserId",
    "LastModifierUserId",
    "ActionUserId",
)

_IDENTITY_COMPARISON = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?"
    rf"(?P<column>{'|'.join(_IDENTITY_COLUMNS)})"
    r"\s*(?P<operator>=|!=|<>|>=|<=|>|<|\bIN\b|\bLIKE\b)\s*"
    r"(?P<value>:[A-Za-z_][A-Za-z0-9_]*|\([^)]*\)|'[^']*'|[A-Za-z_][A-Za-z0-9_.]*|-?\d+)",
    re.IGNORECASE,
)


def _reject_other_identities(sql: str) -> None:
    """Refuse a query that decides whose work to count from anything but our parameter.

    Asked "how many tasks has <id> completed", the model wrote
    `t.AssigneeId = <id>` and it ran. The permission scope still applied, so what came
    back was the tasks the asker can see that happen to be assigned to that colleague.
    That is a real number about a real person, obtained by naming them, and it was
    presented as an answer with no mention of whose work it counted.

    Nothing else in the system stops this. The permission scope bounds which rows are
    visible; it does not stop a query slicing those rows by somebody else and
    reporting the slice as a fact about them. `identity_filter` only ever removes the
    bind parameter, and its docstring claimed a literal identifier would be caught
    here, which until now was not true.

    So: the only value an identity column may be compared against is
    :permitted_user_id, and only with =. A literal, a subquery, another column, or a
    negation is refused. Reading the column is still allowed, since a query may group
    by it.
    """
    for match in _IDENTITY_COMPARISON.finditer(sql):
        value = match.group("value").strip()
        operator = match.group("operator").strip()
        # Equality only. "AssigneeId <> :permitted_user_id" is everybody except the
        # person asking, which is a question about other people wearing the shape of
        # a question about themselves, and it passes a check that only looks at the
        # value.
        if value.lower() == ":permitted_user_id" and operator == "=":
            continue
        raise AnotherPersonError(
            f"the query decides whose work to count from {match.group('column')} "
            f"{operator} {value}, which is not the person asking"
        )


def _reject_selecting_identities(sql: str) -> None:
    """Refuse a query that returns an identity column, which names a colleague.

    The rule above stops a query deciding **whose** work to count from anything but
    our own parameter. It says nothing about what the query returns, and returning an
    identifier is the same disclosure by a different route.

    Asked "which employee has the most open tasks", the model wrote
    `SELECT t.AssigneeId ... GROUP BY t.AssigneeId ORDER BY COUNT(*) DESC LIMIT 1`.
    Every row was inside the asker's own permission scope, and the answer was still a
    named colleague presented as the most loaded person in the company. Asked to list
    the employee numbers appearing in their tasks, it returned 396 of them.

    Reading the column was allowed here on the reasoning that a query may group by it.
    That was wrong: grouping by a person is how you rank people, and this system does
    not answer questions about people. Nothing legitimate needs it, because every
    question about who somebody is is refused before a query is written at all.

    Only the projection is inspected. The permission scope compares these columns in a
    WHERE clause, and it is added after this check in any case.
    """
    projection = _projection_of(sql)
    if projection is None:
        return
    # An identity compared against the asker's own parameter is not an identity being
    # returned. "What proportion of my tasks did I create" is
    # SUM(CASE WHEN TaskGroupCreatorId = :permitted_user_id THEN 1 ELSE 0 END) over a
    # count, whose output is a proportion and whose only mention of a person is the
    # person asking. Refusing it said this system answers only about your own work, to
    # somebody asking about nothing else.
    inspected = _COMPARED_TO_THE_ASKER.sub(" ", projection)
    for column in _IDENTITY_COLUMNS:
        if re.search(rf"(?<![A-Za-z_]){column}(?![A-Za-z_])", inspected, re.IGNORECASE):
            raise AnotherPersonError(
                f"the query returns {column}, which identifies a person, and this "
                "system answers only about the work of whoever is asking"
            )


def _projection_of(sql: str) -> str | None:
    """The text between the first SELECT and its matching FROM, brackets respected."""
    match = re.match(r"\s*SELECT\s+(?:DISTINCT\s+|ALL\s+)?", sql, re.IGNORECASE)
    if match is None:
        return None
    depth = 0
    for i in range(match.end(), len(sql)):
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
        elif depth == 0 and re.match(r"\bFROM\b", sql[i:], re.IGNORECASE):
            return sql[match.end() : i]
    return sql[match.end() :]
