"""The counting path, design doc section 10.

A counting question is converted into a database query, run, and the exact result
reported. The number comes from counting real records; it is never estimated by
the model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DatabaseError

from src import config
from src.sql import identity_filter, safety, schema_description, scope, timeout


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


def generate_sql(question: str) -> str:
    from src.generate import llm, prompts

    raw = llm.generate(
        prompts.SQL_GENERATION.format(
            schema_description=schema_description.schema_description(),
            worked_examples=schema_description.worked_examples(),
            question=question,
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
) -> CountingResult:
    """Generate, check, scope, and run a counting query.

    Every step that could disclose data is enforced here in our own code.
    """
    sql = generated_sql if generated_sql is not None else generate_sql(question)
    result = CountingResult(sql_generated=sql)

    # Before anything else, and before scoping. The model adds identity restrictions
    # the question did not ask for, which narrows a scope our own code already applies
    # and produces a count that is too small. This can only widen, and only within the
    # permission scope, because the scope is added below regardless. See
    # src/sql/identity_filter.py for why that makes it safe.
    sql, dropped_note = identity_filter.drop_unrequested_identity_filter(sql, question)
    if dropped_note:
        result.notes.append(dropped_note)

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

    # Described from the query as written, not the scoped one. The scoped version
    # carries the permission subquery, and taking its WHERE clause put the whole of
    # it — ":permitted_user_id", the assignee subquery, the closing parentheses —
    # into the sentence shown beside the number. The person asking gains nothing
    # from reading our permission internals, and it is always applied anyway.
    result.criteria = describe_criteria(question, checked)
    return result


def describe_criteria(question: str, sql: str) -> str:
    """State the conditions used along with the number, so the figure can be checked.

    Showing what was counted serves the same purpose as showing a source
    (design doc 12.2).
    """
    where = ""
    lowered = sql.lower()
    if " where " in lowered:
        start = lowered.index(" where ") + len(" where ")
        where = sql[start:].split(" LIMIT ")[0].strip()
    return where or f"all records matching: {question}"


def _strip_code_fences(raw: str) -> str:
    text_value = raw.strip()
    if text_value.startswith("```"):
        lines = [line for line in text_value.splitlines() if not line.strip().startswith("```")]
        text_value = "\n".join(lines)
    if text_value.lower().startswith("sql:"):
        text_value = text_value[4:]
    return text_value.strip()
