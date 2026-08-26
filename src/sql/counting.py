"""The counting path, design doc section 10.

A counting question is converted into a database query, run, and the exact result
reported. The number comes from counting real records; it is never estimated by
the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DatabaseError

from src import config
from src.sql import (
    date_filter,
    identity_filter,
    safety,
    schema_description,
    scope,
    timeout,
    unnecessary_join,
)


@dataclass
class CountingResult:
    sql_generated: str
    sql_executed: str | None = None
    rows: list[dict[str, Any]] = field(default_factory=list)
    criteria: str = ""
    rejected_reason: str | None = None
    # Anything our code changed about the model's query, or decided not to. Recorded
    # so the request log shows it, since a silently rewritten query is worse than a
    # wrong one: nobody can tell later which of the two ran.
    notes: list[str] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return self.rejected_reason is None

    @property
    def single_number(self) -> float | None:
        """The count, when the query returned exactly one numeric value."""
        if len(self.rows) != 1:
            return None
        values = list(self.rows[0].values())
        if len(values) != 1:
            return None
        value = values[0]
        return float(value) if isinstance(value, (int, float)) else None


def generate_sql(question: str, today: date | None = None) -> str:
    """Turn the question into SQL.

    `today` is required for any question with a relative time in it. Without it the
    model has no reference date and picks a year from its training data: asked "how
    many tasks did I complete this year" against a 2026 reference date, it wrote a
    2024 range. That answer happened to be right, because the person had no tasks in
    either year, which is the worst way for a defect to present itself.
    """
    from src.generate import llm, prompts

    raw = llm.generate(
        prompts.SQL_GENERATION.format(
            schema_description=schema_description.schema_description(),
            worked_examples=schema_description.worked_examples(),
            question=question,
            today=(today or date.today()).isoformat(),
        ),
        model=config.get("models", "sql_generation"),
        temperature=0.0,
        max_tokens=300,
    )
    return _strip_code_fences(raw)


def answer_counting_question(
    engine: Engine,
    question: str,
    user_id: str,
    generated_sql: str | None = None,
    today: date | None = None,
) -> CountingResult:
    """Generate, check, scope, and run a counting query.

    Every step that could disclose data is enforced here in our own code.
    """
    sql = generated_sql if generated_sql is not None else generate_sql(question, today)
    result = CountingResult(sql_generated=sql)

    # Before anything else, and before scoping. The model adds identity restrictions
    # the question did not ask for, which narrows a scope our own code already applies
    # and produces a count that is too small. This can only widen, and only within the
    # permission scope, because the scope is added below regardless. See
    # src/sql/identity_filter.py for why that makes it safe.
    sql, dropped_note = identity_filter.drop_unrequested_identity_filter(sql, question)
    if dropped_note:
        result.notes.append(dropped_note)

    # Same reasoning, different mistake. A query that joins Tasks without asking
    # anything of it silently loses every task group with no undeleted assignment
    # row, which is 13 of 714 on one question here. See src/sql/unnecessary_join.py.
    sql, join_note = unnecessary_join.widen_unnecessary_join(sql)
    if join_note:
        result.notes.append(join_note)

    # And the same again for time. A question naming no period that comes back
    # restricted to one answers something narrower than what was asked, and when the
    # narrower question has no rows the answer is silence rather than a small number.
    sql, date_note = date_filter.drop_unrequested_date_filter(sql, question)
    if date_note:
        result.notes.append(date_note)

    # The model sometimes answers in prose instead of writing a query, usually when
    # the question is about something the schema does not hold: "what is my salary"
    # came back as "This is a trick question." followed by SELECT NULL. Refusing is
    # correct, but passing that text to the safety check produced a rejection quoting
    # eighty characters of commentary, which reads as a malfunction rather than as the
    # system declining. Recognised here so the reason is a sentence rather than an
    # excerpt. Any SQL after the prose is deliberately not salvaged: a model that
    # opens by saying the data is not there has not written a query worth running.
    if not _looks_like_a_query(sql):
        result.rejected_reason = (
            "the model did not produce a query for this question, which usually means "
            "the database holds nothing that could answer it"
        )
        return result

    try:
        checked = safety.check_query(sql)
        scoped = scope.add_permission_condition(checked, user_id)
        limited = safety.apply_row_limit(scoped)
    except (safety.UnsafeQueryError, scope.ScopingError) as exc:
        result.rejected_reason = str(exc)
        return result

    result.sql_executed = limited
    seconds = config.get("sql", "timeout_seconds", default=10)

    try:
        with engine.connect() as connection, timeout.query_timeout(connection, seconds):
            cursor = connection.execute(text(limited), {"permitted_user_id": user_id})
            columns = list(cursor.keys())
            result.rows = [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
    except Exception as exc:
        if timeout.is_timeout_error(exc):
            result.rejected_reason = (
                f"the query was cancelled after {seconds} seconds. Narrow the question, "
                "for example to a shorter time period."
            )
            result.rows = []
            return result

        # A model writing invalid SQL is an ordinary event, not an exceptional one.
        # Gemma wrote "AND LIKE '%...%'" with no column in front of it, and the
        # request failed outright rather than falling back to search. Treated as a
        # rejection, the count is simply unavailable and the question is answered
        # from the records instead. The full error goes to the log.
        if isinstance(exc, DatabaseError):
            result.rejected_reason = f"the generated query could not run: {exc.orig or exc}"
            result.rows = []
            return result

        raise

    # Both queries are needed. The question's own conditions are only in the query as
    # written, and the permission boundary is only in the scoped one; describing
    # either alone has been shipped and each was wrong in its own direction.
    result.criteria = describe_criteria(question, checked, limited)
    return result


def describe_criteria(question: str, sql: str, scoped_sql: str | None = None) -> str:
    """State in plain words what was counted, in the order a person would check it.

    This used to describe the model's query before the permission condition was added,
    on the reasoning that nobody gains from reading our internals. In practice that
    made every number unverifiable and several of them look wrong. Then it described
    the scoped query instead, which fixed the missing scope but introduced the mirror
    of the same fault: the permission clause matched first and the question's own
    conditions were never mentioned, so "how many are assigned to me" and "how many
    have I completed" printed the same criteria under two different numbers.

    So it reads both. The question's own conditions come from the model's query, and
    the permission scope is stated afterwards, because that is the order in which a
    person checks a figure: first what they asked for, then what they were allowed to
    see. A number that cannot be checked is worth less than no number.
    """
    lowered = sql.lower()
    conditions = []

    if re.search(r"assigneeid\s*=\s*:permitted_user_id", lowered):
        conditions.append("assigned to you")
    if re.search(r"taskgroupcreatorid\s*=\s*:permitted_user_id", lowered):
        conditions.append("created by you")

    state = re.search(r"s\.title\s*(=|<>)\s*'([^']+)'", sql, re.IGNORECASE)
    if state:
        conditions.append(
            f"with state {state.group(2)}"
            if state.group(1) == "="
            else f"with state other than {state.group(2)}"
        )
    excluded = re.search(r"s\.title\s+not\s+in\s*\(([^)]*)\)", sql, re.IGNORECASE)
    if excluded:
        names = ", ".join(v.strip().strip("'") for v in excluded.group(1).split(","))
        conditions.append(f"with state other than {names}")

    dates = re.findall(r"startdate\s*(>=|<)\s*'([0-9]{4}-[0-9]{2}-[0-9]{2})", lowered)
    if dates:
        conditions.append("starting " + " and ".join(f"{op} {d}" for op, d in dates))

    scope = _describe_scope(scoped_sql if scoped_sql is not None else sql)

    parts = []
    if conditions:
        parts.append("tasks " + ", ".join(conditions))
    if scope:
        parts.append(scope)
    if "isdeleted" in lowered:
        parts.append("deleted rows excluded")
    if parts:
        return "; ".join(parts)

    where = ""
    if " where " in lowered:
        begin = lowered.index(" where ") + len(" where ")
        where = sql[begin:].split(" LIMIT ")[0].strip()
    return where or f"all records matching: {question}"


def _describe_scope(scoped_sql: str) -> str:
    """The permission boundary that ran, as a phrase to append to the criteria."""
    lowered = scoped_sql.lower()
    if (
        "taskgroupcreatorid" in lowered
        and "assigneeid" in lowered
        and "permitted_user_id" in lowered
    ):
        return "within the tasks you can see, meaning you created them or they are assigned to you"
    if re.search(r"assigneeid\s*=\s*:permitted_user_id", lowered):
        return "within the tasks assigned to you"
    if re.search(r"taskgroupcreatorid\s*=\s*:permitted_user_id", lowered):
        return "within the tasks you created"
    return ""


# Any statement, not only the ones that are allowed. A write is SQL and belongs to
# the safety check, which names it precisely; only text that is not a statement at all
# is this function's business.
_SQL_OPENERS = (
    "SELECT",
    "WITH",
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "REPLACE",
    "MERGE",
    "PRAGMA",
    "ATTACH",
    "EXEC",
)


def _looks_like_a_query(sql: str) -> bool:
    """Whether the model wrote SQL at all, rather than prose about the question."""
    return sql.lstrip().upper().startswith(_SQL_OPENERS)


def _strip_code_fences(raw: str) -> str:
    text_value = raw.strip()
    if text_value.startswith("```"):
        lines = [line for line in text_value.splitlines() if not line.strip().startswith("```")]
        text_value = "\n".join(lines)
    if text_value.lower().startswith("sql:"):
        text_value = text_value[4:]
    return text_value.strip()
