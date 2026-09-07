"""The counting path, design doc section 10.

A counting question is converted into a database query, run, and the exact result
reported. The number comes from counting real records; it is never estimated by
the model.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, NamedTuple

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DatabaseError, StatementError

from src import config
from src.sql import (
    between_bounds,
    column_names,
    contradiction,
    counted_thing,
    date_filter,
    deleted_rows,
    dropped_detail,
    duplicate_rows,
    durations,
    fanned_out_counts,
    follow_up,
    function_names,
    identity_filter,
    impossible_dates,
    malformed,
    out_of_scope,
    overdue,
    period_column,
    reach_taskgroups,
    redundant_scope,
    relative_dates,
    safety,
    sanity,
    schema_description,
    scope,
    scope_restated,
    state_filter,
    state_label,
    state_names,
    timeout,
    unnecessary_join,
    untyped_comparison,
    year_bounds,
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
    # Set only when the refusal is worth showing to the person who asked, rather than
    # being an internal reason for falling back to search.
    refusal_message: str | None = None
    # Set when the number contradicts the scope it says it counted. See
    # src/sql/sanity.py: this is the one check here that does not need to know how the
    # fault was produced.
    warning: str | None = None
    # A few of the rows the count counted, so a number is not the only thing offered.
    examples: list[dict[str, Any]] = field(default_factory=list)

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


# A mistyped pronoun, corrected before the model sees the question. Everywhere else in
# this system the model is given the question exactly as it was typed, deliberately, so
# that nothing we do can change what was asked. This is the one exception, and it earns
# it: "how many tasks are assigned to em" was read by the model as a question about a
# person called em, which put an identity into the query, which the safety check refused
# as a question about somebody else. The person had asked about themselves and was told
# they may not ask about others.
#
# Only "me" is repaired, and only where a preposition makes the reading certain. A typo
# anywhere else is left alone, because the model handles ordinary misspellings well and
# rewriting a question is a power worth using once.
_MISTYPED_ME = re.compile(r"\b(to|for|by)\s+em\b", re.IGNORECASE)


def _pronouns_repaired(question: str) -> str:
    return _MISTYPED_ME.sub(lambda m: f"{m.group(1)} me", question)


def generate_sql(question: str, today: date | None = None, earlier: str | None = None) -> str:
    """Turn the question into SQL.

    `today` is required for any question with a relative time in it. Without it the
    model has no reference date and picks a year from its training data: asked "how
    many tasks did I complete this year" against a 2026 reference date, it wrote a
    2024 range. That answer happened to be right, because the person had no tasks in
    either year, which is the worst way for a defect to present itself.
    """
    from src.generate import llm, prompts

    # A question that points back at an earlier one is handed both. The prompt itself
    # is untouched: the pair goes into the slot the question goes into, so a question
    # that stands on its own reaches the model exactly as it always has.
    asked = _pronouns_repaired(question)
    if earlier:
        asked = follow_up.with_the_earlier_question(asked, earlier)

    raw = llm.generate(
        prompts.SQL_GENERATION.format(
            schema_description=schema_description.schema_description(),
            worked_examples=schema_description.worked_examples(today),
            question=asked,
            today=(today or date.today()).isoformat(),
        ),
        model=config.get("models", "sql_generation"),
        temperature=0.0,
        max_tokens=300,
    )
    return _strip_code_fences(raw)


# Each correction takes the query, the question and the reference date, and returns
# the query with a note when it changed anything. The uniform shape is what lets them
# be a list rather than seven near identical blocks, and what makes the order visible
# in one place rather than spread down a function.
class Correction(NamedTuple):
    """One rewrite applied to the model's query before it runs.

    `name` is what the request log calls it. `apply` takes the query, the question,
    the reference date and the asker's identifier, and returns the query with a note
    when it changed anything. Most corrections need two of those four; the uniform
    shape is what lets them be a list rather than thirteen near identical blocks, and
    what puts the order in one place instead of spread down a function.
    """

    name: str
    apply: Callable[[str, str, date, str], tuple[str, str | None]]


# Twenty four corrections, in this order. Each one is a fault the model commits reliably
# enough that a prompt cannot be trusted with it, and each is documented in its own
# module with the question that produced it.
#
# Every one either widens the query or narrows it inside the permission scope, and the
# scope is added afterwards regardless, so none can reach a row the person may not
# see. A botched rewrite produces malformed SQL, which the safety check rejects.
#
# The order is not arbitrary and the notes below say why. Shape comes first because a
# statement that does not parse cannot be read by anything after it; names next
# because a rule looking for AssigneeId does not recognise AssignedTo; then the
# conditions; then shape again, once the conditions are settled.
_CORRECTIONS: tuple[Correction, ...] = (
    # A statement that does not parse cannot be read by any rule below, and the
    # permission scope wrapped around it produces something further from valid still.
    Correction("missing keyword", lambda sql, question, today, user: malformed.repair(sql)),
    # A column named plausibly and wrongly makes every rule below miss, and the query
    # fails outright when it runs. See what the growing schema description cost here.
    Correction(
        "column name",
        lambda sql, question, today, user: column_names.correct_column_names(sql),
    ),
    # A column the model invents to name the permission boundary. Removed rather than
    # renamed, because the boundary is added by our own code to every query and there
    # is nothing for it to be renamed to.
    Correction(
        "restated permission scope",
        lambda sql, question, today, user: redundant_scope.drop_restated_scope(sql),
    ),
    # Before every guard that reads the identity conditions, because a query restating
    # the permission scope mentions TaskGroups twice and cannot be scoped at all.
    Correction(
        "scope restated",
        lambda sql, question, today, user: scope_restated.drop_restated_scope(sql),
    ),
    # And a query that never mentions TaskGroups at all, which cannot be scoped and
    # would otherwise be refused with nothing useful to fall back on.
    Correction(
        "reach the permission table",
        lambda sql, question, today, user: reach_taskgroups.reach_the_permission_table(sql),
    ),
    # And the same one level down. A misspelled function fails the statement just as a
    # misspelled column does, and it fails in a way that reads as missing data: asked
    # which task took the longest, JULIARY for julianday left the question answered
    # from prose, saying the records do not record how long a task took.
    Correction(
        "function name",
        lambda sql, question, today, user: function_names.correct_function_names(sql),
    ),
    # Identity, three ways, and the order among them matters. A restriction the
    # question did not ask for is removed first, then one it did ask for is added, then
    # the asker's own number written out is turned back into the parameter.
    #
    # That last step is deliberately last. Running it first turned "how many tasks user
    # <id> has completed", asked by <id>, into a query holding the bind parameter,
    # which the removal step then stripped because the phrase does not read as naming a
    # role: the answer became 7,890 rather than 155.
    Correction(
        "identity not asked for",
        lambda sql, question, today, user: identity_filter.drop_unrequested_identity_filter(
            sql, question
        ),
    ),
    Correction(
        "identity missing",
        lambda sql, question, today, user: identity_filter.add_requested_identity_filter(
            sql, question
        ),
    ),
    Correction(
        "own identifier",
        lambda sql, question, today, user: identity_filter.substitute_own_identifier(sql, user),
    ),
    # State: the spelling first, because SQLite compares strings case sensitively and
    # 'Waiting for Approve' matches nothing at all, then whether the condition was
    # asked for. A question naming no state that comes back restricted to one answers
    # something narrower: "what was my last task" became "my last completed task".
    Correction(
        "state spelling",
        lambda sql, question, today, user: state_names.correct_state_names(sql),
    ),
    # The state, given the name State so the answer does not show it under the heading
    # Title and read as the task's own name. See src/sql/state_label.py.
    Correction(
        "state shown as the title",
        lambda sql, question, today, user: state_label.name_the_state(sql),
    ),
    Correction(
        "state not asked for",
        lambda sql, question, today, user: state_filter.drop_unrequested_state_filter(
            sql, question
        ),
    ),
    # Time. A range written with BETWEEN becomes its two bounds first, because every
    # correction below reads a bound as a column, an operator and a value, and none of
    # them could see a BETWEEN at all. See src/sql/between_bounds.py.
    Correction(
        "between as two bounds",
        lambda sql, question, today, user: between_bounds.as_two_bounds(sql),
    ),
    # A year written as a function on the column becomes a range over the column
    # next, so that everything after this sees one shape of date filter rather than
    # two, including the criteria line, which can describe a range and cannot describe
    # a function. See src/sql/year_bounds.py.
    Correction(
        "year as a range",
        lambda sql, question, today, user: year_bounds.as_a_range(sql),
    ),
    # Then remove a range nobody asked for before correcting one that was asked for,
    # so the correction is never applied to a range that should not exist.
    Correction(
        "date range not asked for",
        lambda sql, question, today, user: date_filter.drop_unrequested_date_filter(sql, question),
    ),
    Correction(
        "relative period",
        lambda sql, question, today, user: relative_dates.correct_relative_range(
            sql, question, today
        ),
    ),
    # Last of the date corrections, once the range is final: a period is about when the
    # work is scheduled, not when the row was last touched. See src/sql/period_column.py.
    Correction(
        "period reads the wrong date",
        lambda sql, question, today, user: period_column.correct_period_column(sql, question),
    ),
    # After the state corrections, so a query that already names a state is left alone,
    # and after the dates, because it matches a deadline against a written literal.
    Correction(
        "overdue means unfinished",
        lambda sql, question, today, user: overdue.require_unfinished(sql, question, today),
    ),
    # Alongside it, for the same reason: a quantity that is not defined for a row
    # should not be the answer to a question about that quantity.
    Correction(
        "duration needs both dates in order",
        lambda sql, question, today, user: durations.require_a_real_duration(sql),
    ),
    # Every column counting the same thing. A task group holds many tasks, so a sum
    # over joined rows multiplies each group by how many it has, and a query that
    # protects its first column with DISTINCT and leaves the rest as sums reports four
    # figures of which one is right.
    Correction(
        "count groups not rows",
        lambda sql, question, today, user: fanned_out_counts.count_groups_not_rows(sql),
    ),
    # Shape again, once the conditions are settled. An inner join on Tasks the question
    # needs nothing from drops task groups; a listing join repeats them; and a join
    # without its own deleted-row test counts assignments that no longer exist.
    Correction(
        "unnecessary join",
        lambda sql, question, today, user: unnecessary_join.widen_unnecessary_join(sql),
    ),
    Correction(
        "duplicate rows",
        lambda sql, question, today, user: duplicate_rows.deduplicate_rows(sql),
    ),
    Correction(
        "deleted rows written unsafely",
        lambda sql, question, today, user: deleted_rows.make_null_safe(sql),
    ),
    Correction(
        "deleted rows",
        lambda sql, question, today, user: deleted_rows.exclude_deleted_task_rows(sql),
    ),
)


def _declined_after_writing_a_query(result: CountingResult, question: str, sql: str) -> bool:
    """Whether to stop, having read the query the model wrote.

    Each of these needs the finished query as well as the question, which is why
    they run here rather than beside the checks that read the question alone. The
    first refuses, because searching the records for a date that does not exist
    would spend a minute confirming the same absence. The other two decline, so the
    records answer instead: a count of the wrong thing is worthless, and the right
    answer is sometimes in the prose.
    """
    # A date that cannot exist, read from the finished query rather than the question,
    # because a date reaches the query as a literal whatever wording produced it. This
    # is a refusal rather than a decline: searching the records for 29 February 2023
    # would spend a minute confirming the same absence by a worse route.
    impossible = impossible_dates.impossible_date_in_question(question) or (
        impossible_dates.impossible_date_in(sql)
    )
    if impossible is not None:
        result.rejected_reason = f"the question asks about {impossible}, which is not a real date"
        result.refusal_message = impossible_dates.explain(impossible)
        return True

    # A column of numbers compared against a word, which cannot match and returns a
    # confident zero. See src/sql/untyped_comparison.py.
    untyped = untyped_comparison.compared_against_a_word(sql)
    if untyped is not None:
        column, value = untyped
        result.rejected_reason = (
            f"the query compares {column}, which holds numbers, against {value!r}"
        )
        result.refusal_message = untyped_comparison.explain(column, value)
        return True

    # A period the query restricts to that nobody named. Removing it is only safe in a
    # WHERE clause, and the one this exists for sits inside a CASE WHEN, so it is
    # declined instead: the records then answer, which for "the average number of tasks
    # per month" is an honest account rather than 0.75. See src/sql/date_filter.py.
    invented = date_filter.invented_period_in(sql, question)
    if invented is not None:
        result.rejected_reason = (
            f"the query restricts to {invented}, a period the question never named, "
            f"so the figure would answer a narrower question than the one asked"
        )
        return True

    missing = counted_thing.unrelated_subject(question, sql)
    if missing is not None:
        # A decline rather than a refusal, so the records are searched instead. The
        # count is certainly wrong, and the answer is not always absent: "how many
        # posts go on the channel" was answered 29,770, and the records say two per
        # channel, in a task nobody would find by counting rows. Refusing outright
        # threw that away along with the wrong number.
        result.rejected_reason = (
            f"the question counts {missing}, which is not something this data holds, "
            f"so the number would be a count of tasks under another name"
        )
        return True

    return False


def _refused_before_writing_a_query(question: str, user_id: str) -> CountingResult | None:
    """What to answer without generating anything, or None to go on and write a query.

    Both checks read the question rather than the query, and both exist because the
    model's response to a question it cannot express is to answer a different one. Asked
    for something that cannot be true it drops half the question and counts the rest;
    asked about a colleague it drops the colleague and counts the asker. Neither is
    visible in the SQL, which looks perfectly ordinary in both cases.
    """
    impossible_pair = contradiction.impossible_pair_in(question)
    if impossible_pair is not None:
        result = CountingResult(sql_generated="")
        result.rejected_reason = f"the question asks for {impossible_pair}, which nothing can be"
        result.refusal_message = contradiction.explain(impossible_pair)
        return result

    refusal = out_of_scope.refusal_for(question, user_id)
    if refusal is not None:
        result = CountingResult(sql_generated="")
        result.rejected_reason = "the question is outside what this system answers"
        result.refusal_message = refusal
        return result

    return None


def answer_counting_question(
    engine: Engine,
    question: str,
    user_id: str,
    generated_sql: str | None = None,
    today: date | None = None,
    on_stage: Callable[[str], None] | None = None,
    history: str = "",
) -> CountingResult:
    """Generate, check, scope, and run a counting query.

    Every step that could disclose data is enforced here in our own code.
    """
    # Read the question before writing anything. Both kinds of fault below are the
    # model ignoring part of what was asked, so no query it writes will show them: a
    # question about a colleague comes back as a query about the asker, and a question
    # about pay comes back as a query about tasks. Neither can be detected from the
    # SQL, because the SQL looks perfectly ordinary.
    #
    # The pipeline checks this too, before it chooses a route. Repeated here because
    # this function is also called directly, by scripts/db.py, and a rule this
    # important should not depend on every caller remembering it.
    stage = on_stage or (lambda _: None)

    refusal = _refused_before_writing_a_query(question, user_id)
    if refusal is not None:
        return refusal

    # A question whose subject is only named in an earlier question. See
    # src/sql/follow_up.py: answered against the earlier question when there is one,
    # and refused when there is not, because counting everything is the wrong answer
    # to "how many of those" and is wrong in the direction that looks right.
    earlier = None
    if follow_up.looks_back(question):
        # The whole chain back to the question that named its own subject, not just the
        # last one. See src/sql/follow_up.py: the third question in a chain resolved
        # against the second, which is itself a fragment, and the counts stopped
        # reconciling.
        earlier = follow_up.conversation_so_far(history) or None
        if earlier is None:
            refused = CountingResult(sql_generated="")
            refused.rejected_reason = "the question refers to an earlier one and there is none"
            refused.refusal_message = follow_up.NOTHING_TO_POINT_AT
            return refused

    # Everything after this reads the question to decide what the person asked for.
    # For a question that points back, what they asked for is in both, so both are what
    # it reads. Without this the model wrote the right query for "and how many of those
    # are completed" and `identity not asked for` removed the condition carrying the
    # word "those", on the grounds that the current sentence does not mention who the
    # tasks are assigned to. It does not. The earlier one does.
    asked_for = " ".join([*earlier, question]) if earlier else question

    # Passed only when there is one, so a question that stands on its own reaches
    # generate_sql with exactly the call it has always had.
    pointing_back = {"earlier": earlier} if earlier else {}

    stage("writing")
    sql = (
        generated_sql
        if generated_sql is not None
        else generate_sql(question, today, **pointing_back)
    )
    own_work = generated_sql is None

    # The model occasionally answers in prose where a query was asked for, and asking
    # again almost always produces one. "أنا خلصت كام تاسك لحد دلوقتي" came back without
    # a query once in a consistency run and answered 155 on the next three attempts,
    # from the same question and the same reference date.
    #
    # One retry, and only when this function generated the query itself: a caller that
    # supplied one is testing that exact text and must get it back unchanged. A second
    # failure is left to stand, because a model that will not write a query twice is
    # saying something about the question rather than having a bad moment.
    if generated_sql is None and not _looks_like_a_query(_trim_leading_noise(sql)):
        sql = generate_sql(question, today, **pointing_back)

    result = CountingResult(sql_generated=sql)

    # Twenty four corrections, in this order, each one a fault the model commits reliably
    # enough that a prompt cannot be trusted with it. Every one either widens the query
    # or narrows it inside the permission scope, and the scope is added afterwards
    # regardless, so none of them can reach a row the person may not see. A botched
    # rewrite produces malformed SQL, which the safety check rejects.
    #
    # The order is not arbitrary and the comments in each module say why. Identity is
    # settled first, because the join guards read whether the query asks anything of
    # Tasks and the identity condition is one of the things they read. Dates come next,
    # removing an invented range before correcting a real one, so the correction is not
    # applied to a range that should not be there at all. Shape comes last, once the
    # conditions are final.
    stage("correcting")
    for correction in _CORRECTIONS:
        sql, note = correction.apply(sql, asked_for, today or date.today(), user_id)
        if note:
            result.notes.append(f"{correction.name}: {note}")

    # The model sometimes answers in prose instead of writing a query, usually when
    # the question is about something the schema does not hold: "what is my salary"
    # came back as "This is a trick question." followed by SELECT NULL. Refusing is
    # correct, but passing that text to the safety check produced a rejection quoting
    # eighty characters of commentary, which reads as a malfunction rather than as the
    # system declining. Recognised here so the reason is a sentence rather than an
    # excerpt. Any SQL after the prose is deliberately not salvaged: a model that
    # opens by saying the data is not there has not written a query worth running.
    sql = _trim_leading_noise(sql)
    if not _looks_like_a_query(sql):
        result.rejected_reason = (
            "the model did not produce a query for this question, which usually means "
            "the database holds nothing that could answer it"
        )
        return result

    # The subject of the question, against the query that is about to answer it. This
    # runs on the finished query so a topic the model did filter on counts as an
    # answer, and before the query runs because there is nothing worth learning from a
    # count of the wrong thing. See src/sql/counted_thing.py.
    if _declined_after_writing_a_query(result, asked_for, sql):
        return result

    stage("verifying")
    try:
        checked = safety.check_query(sql)
        scoped = scope.add_permission_condition(checked, user_id)
        limited = safety.apply_row_limit(scoped)
    except safety.AnotherPersonError as exc:
        # A real question about a real colleague. Saying "the count is unavailable"
        # here would be true and useless, and falling through to searching the records
        # would spend two minutes arriving at the same place. The person is told what
        # the boundary is instead.
        result.rejected_reason = str(exc)
        result.refusal_message = out_of_scope.ANOTHER_PERSON
        return result
    except (safety.UnsafeQueryError, scope.ScopingError) as exc:
        result.rejected_reason = str(exc)
        return result

    stage("running")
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
        # A database that cannot be opened is not a query that failed. Both arrive
        # here as a DatabaseError, and treating them alike sent a counting question to
        # the search path, which reported that the records do not contain the number.
        # An unreachable database has no bearing on what the records contain.
        if _is_unreachable(exc):
            result.rejected_reason = f"the task database could not be reached: {exc.orig or exc}"
            result.refusal_message = out_of_scope.DATABASE_UNREACHABLE
            result.rows = []
            return result

        # StatementError as well as DatabaseError. A query the driver refuses before
        # it reaches the database, such as one naming a bind parameter nothing
        # supplies, arrives as the former, and treating only the latter as an ordinary
        # failure meant the request raised rather than falling back to search.
        if isinstance(exc, DatabaseError | StatementError):
            # One more attempt when the model named a column that does not exist and we
            # wrote the query ourselves. `column_names` maps the wrong names it reaches
            # for repeatedly; this covers the ones it invents once. Asked for visible,
            # assigned, completed and created counts together, it wrote
            # TaskGroups.IsVisible, which is not a column and not a concept: visibility
            # is the permission scope and is added afterwards regardless.
            #
            # The second attempt passes its own query in, so own_work is false inside it
            # and there is no third.
            if own_work and "no such column" in str(exc.orig or exc).lower():
                return answer_counting_question(
                    engine,
                    question,
                    user_id,
                    generated_sql=generate_sql(question, today),
                    today=today,
                )
            result.rejected_reason = f"the generated query could not run: {exc.orig or exc}"
            result.rows = []
            return result

        raise

    # Both queries are needed. The question's own conditions are only in the query as
    # written, and the permission boundary is only in the scoped one; describing
    # either alone has been shipped and each was wrong in its own direction.
    result.criteria = describe_criteria(asked_for, checked, limited)
    result.examples = _sample_counted_rows(engine, limited, user_id, seconds)

    # Last, once the number and the sentence describing it both exist, because the
    # check is on the two of them together rather than on either alone.
    #
    # Two warnings, and both are warnings for the same reason: each describes something
    # that is usually a fault and is occasionally not, and a person shown the figure
    # alongside the doubt can settle it in seconds where a refusal would take that away.
    warnings = [
        sanity.warning_for(engine, user_id, result.criteria, sanity.countable_figure(result.rows)),
        sanity.every_figure_checked(engine, user_id, result.rows),
        sanity.zero_that_depends_on_the_column(engine, limited, user_id, result.single_number),
        sanity.overlap_note(engine, user_id, result.criteria, result.rows),
        dropped_detail.warning_for(question, checked, user_id),
    ]
    said = [warning for warning in warnings if warning]
    result.warning = "\n\n".join(said) if said else None
    return result


def _sample_counted_rows(engine, sql: str, user_id: str, seconds: float) -> list[dict[str, Any]]:
    """A few of the actual rows behind a count, named rather than tallied.

    A count arrives with nothing to check it against. "873" is either right or wrong
    and the person reading it has no way to tell which, and the honest note underneath
    saying the number came from a query rather than from text does not help: it
    explains why there are no sources without giving them any.

    So the same query runs again with its select list replaced by the task's id and
    title and a small limit. Same conditions, same permission scope, same everything
    else, because it is the same query. What comes back is a handful of the tasks that
    were counted, by name.

    Best effort. This is evidence offered alongside an answer that already exists, so
    a failure here loses the examples and never the count.
    """
    rewritten = _as_row_query(sql)
    if rewritten is None:
        return []
    try:
        with engine.connect() as connection, timeout.query_timeout(connection, seconds):
            cursor = connection.execute(text(rewritten), {"permitted_user_id": user_id})
            columns = list(cursor.keys())
            return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]
    except Exception:
        return []


# A count over task groups, whose select list can be swapped for the rows themselves.
# Anything else is left alone: a grouped count or an aggregate over several columns
# has no single obvious set of example rows, and guessing one would show the wrong
# thing under the right number.
_PLAIN_COUNT = re.compile(
    r"^SELECT\s+COUNT\s*\(\s*(?:DISTINCT\s+)?[A-Za-z_][A-Za-z0-9_.]*\s*\)\s+FROM\s",
    re.IGNORECASE,
)
_EXAMPLE_ROWS = 5


def _as_row_query(sql: str) -> str | None:
    """The same query, returning the rows it counted instead of how many there were."""
    if not _PLAIN_COUNT.match(sql.strip()):
        return None
    if re.search(r"\bGROUP\s+BY\b", sql, re.IGNORECASE):
        return None
    rewritten = _PLAIN_COUNT.sub(
        "SELECT DISTINCT TaskGroups.Id, TaskGroups.Title FROM ", sql.strip(), count=1
    )
    rewritten = re.sub(r"\bLIMIT\s+\d+\s*$", "", rewritten, flags=re.IGNORECASE).strip()
    # Newest first. Without an order the database returns whichever rows it reaches
    # first, which is the oldest, so "what is assigned to me" and "how many of those
    # are completed" both illustrated themselves with the same five tasks from 2019.
    # Both lists were correct and the pair read as though the second question had been
    # ignored. Recent work is also the more useful answer to "show me some of them".
    return f"{rewritten} ORDER BY TaskGroups.StartDate DESC LIMIT {_EXAMPLE_ROWS}"


def describe_criteria(question: str, sql: str, scoped_sql: str | None = None) -> str:
    """State in plain words what was counted, leaving nothing out.

    Three versions of this have been wrong, each in a way that made a correct number
    unverifiable. The first described the model's query before the permission scope
    was added, so a count of the person's own work looked like a count of everyone's.
    The second described the scoped query instead, so the permission clause matched
    first and the question's own conditions were never mentioned: "how many are
    assigned to me" and "how many have I completed" printed identical criteria under
    different numbers. The third read both, but recognised `=` and `<>` on the state
    column and not `!=`, so "how many assigned to me are not completed" returned the
    right number, 718, described as though nothing had been excluded.

    The pattern in those failures is not that a pattern was missing. It is that the
    description was assembled from conditions the code knew how to phrase, and stayed
    silent about the rest, which means it could always be wrong in the one direction
    that matters and never look wrong.

    So this works the other way round. Every comparison in the query is extracted
    first, then each is phrased if there is a phrasing for it and shown as written if
    there is not. A condition the code does not understand makes the sentence uglier.
    It can no longer make the sentence incomplete.
    """
    described, leftover = _describe_conditions(sql)
    scope = _describe_scope(scoped_sql if scoped_sql is not None else sql)

    parts = []
    if described:
        parts.append("tasks " + ", ".join(described))
    if scope:
        parts.append(scope)
    if leftover:
        parts.append("also " + "; also ".join(leftover))
    if _excludes_deleted(sql):
        parts.append("deleted rows excluded")
    if parts:
        return "; ".join(parts)
    return f"all records matching: {question}"


# Every comparison a WHERE clause can carry, as column, operator and value. Read from
# the query rather than looked for one at a time, so that a condition with no phrasing
# is still seen.
_COMPARISON = re.compile(
    r"(?:(?P<table>[A-Za-z_][A-Za-z0-9_]*)\s*\.\s*)?"
    r"(?P<column>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s*(?P<operator>>=|<=|<>|!=|=|>|<|\bNOT\s+IN\b|\bIN\b|\bLIKE\b|\bIS\s+NOT\b|\bIS\b)"
    r"\s*(?P<value>'[^']*'|\([^)]*\)|:[A-Za-z_][A-Za-z0-9_]*|NULL|-?\d+(?:\.\d+)?|[A-Za-z_][A-Za-z0-9_.]*)",
    re.IGNORECASE,
)

# Conditions that are plumbing rather than an answer to anything: join keys, the
# deleted-row test reported separately, and our own permission parameter, which the
# scope sentence covers.
_PLUMBING_COLUMNS = {"isdeleted", "taskgroupid", "taskstateid", "id"}

# Two vocabularies, because "progress after 50" is not English. Which one applies is
# decided by the column, not the operator.
_TIME_WORDS = {">": "after", ">=": "from", "<": "before", "<=": "up to", "=": "on"}
_NUMBER_WORDS = {
    ">": "more than",
    ">=": "at least",
    "<": "less than",
    "<=": "at most",
    "=": "of",
}


def _describe_conditions(sql: str) -> tuple[list[str], list[str]]:
    """Phrase every condition in the query. Returns the phrased and the unphrased."""
    described: list[str] = []
    leftover: list[str] = []

    # A part of a date pulled out and compared, which the comparison pattern cannot see
    # because the column sits inside a call rather than beside the operator. "How many
    # tasks started at midnight" is `strftime('%H:%M', StartDate) = '00:00'`, and it was
    # invisible: sixteen tasks counted, and a criteria line naming no condition at all.
    for match in _DATE_PART.finditer(sql):
        label = _DATE_LABELS.get(match.group("column").lower(), match.group("column").lower())
        described.append(
            f"{label} where {_PART_LABELS.get(match.group('part'), 'that part')} "
            f"is {match.group('value')}"
        )

    for match in _COMPARISON.finditer(sql):
        column = match.group("column").lower()
        operator = " ".join(match.group("operator").split()).lower()
        value = match.group("value").strip()

        if operator.startswith("is"):
            # Plumbing on the deleted-row columns, and the answer to the question on
            # every other one. "How many of my tasks have no due date" is `EndDate IS
            # NULL`, and skipping it printed a count with nothing beside it to say what
            # had been counted.
            if column in _PLUMBING_COLUMNS:
                continue
            # A noun, not the preposition the range vocabulary uses: "due before
            # 2026-08-29" is a range and "with no due date" is an absence, and the same
            # word cannot do both.
            label = _ABSENCE_LABELS.get(column, column)
            missing = value.strip().upper() == "NULL" and "not" not in operator
            described.append(f"with no {label}" if missing else f"with a {label}")
            continue
        if value.lower() == ":permitted_user_id":
            if column == "assigneeid":
                described.append("assigned to you")
            elif column == "taskgroupcreatorid":
                described.append("created by you")
            continue
        if column in _PLUMBING_COLUMNS:
            continue
        if _is_column_reference(value):
            continue  # a join condition, not a filter

        phrase = _phrase(column, operator, value, match.group("table"))
        (described if phrase else leftover).append(phrase or _verbatim(match))

    return _merge_ranges(_deduplicated(described)), _deduplicated(leftover)


def _phrase(column: str, operator: str, value: str, table: str | None = None) -> str | None:
    """A readable phrase for one condition, or None when there is no good one."""
    literal = value.strip("'")

    if column == "title" and not literal.isdigit():
        # Two different columns are called Title, and calling both of them a state was
        # wrong in a way that looked like an answer. Asked which month a broadcast
        # happened in, the query matched TaskGroups.Title against the topic, found
        # nothing, and the criteria line said "tasks with state broadcast بتاع نون",
        # naming a state nothing has and no reader could question.
        if (table or "").lower() in ("taskgroups", "g", "tg"):
            if operator == "=":
                return f"named exactly {literal}"
            if operator in ("<>", "!="):
                return f"not named {literal}"
            return None
        if operator == "=":
            return f"with state {literal}"
        if operator in ("<>", "!="):
            return f"with state other than {literal}"
        if operator in ("in", "not in"):
            names = ", ".join(v.strip().strip("'") for v in literal.strip("()").split(","))
            return f"with state {names}" if operator == "in" else f"with state other than {names}"
        return None

    if column in _DATE_LABELS:
        word = _TIME_WORDS.get(operator)
        return f"{_DATE_LABELS[column]} {word} {literal}" if word else None

    if column in _NUMBER_LABELS:
        word = _NUMBER_WORDS.get(operator)
        return f"{_NUMBER_LABELS[column]} {word} {literal}" if word else None

    return None


_DATE_LABELS = {
    "startdate": "starting",
    "enddate": "due",
    "taskstatedate": "last changed",
}

_NUMBER_LABELS = {"percentage": "progress", "rate": "rating", "weight": "weight"}

# What a column is called when the condition is that it holds nothing.
_ABSENCE_LABELS = {
    "startdate": "start date",
    "enddate": "due date",
    "taskstatedate": "date of its last state change",
    "title": "title",
    "description": "description",
    "assigneeid": "assignee",
    "percentage": "progress recorded",
}

# A date part pulled out with strftime and compared against a literal.
_DATE_PART = re.compile(
    r"strftime\s*\(\s*'(?P<part>%[^']*)'\s*,\s*"
    r"(?:[A-Za-z_][A-Za-z0-9_]*\s*\.\s*)?(?P<column>StartDate|EndDate|TaskStateDate)\s*\)"
    r"\s*(?:=|==)\s*'(?P<value>[^']*)'",
    re.IGNORECASE,
)

_PART_LABELS = {
    "%Y": "the year",
    "%m": "the month",
    "%d": "the day",
    "%Y-%m": "the month",
    "%H:%M": "the time",
    "%H": "the hour",
    "%W": "the week",
    "%Y-%W": "the week",
}


def _merge_ranges(described: list[str]) -> list[str]:
    """Fold a lower and an upper bound on one field into a single phrase.

    "starting from 2025-01-01, starting before 2026-01-01" is two true statements
    about one range, and reads as though two separate conditions applied.
    """
    lower: dict[str, str] = {}
    upper: dict[str, str] = {}
    others = []
    for phrase in described:
        parts = phrase.split()
        if len(parts) == 3 and parts[0] in set(_DATE_LABELS.values()):
            field, word, value = parts
            if word in ("from", "after"):
                lower[field] = value
                continue
            if word in ("before", "up to"):
                upper[field] = value
                continue
        others.append(phrase)

    merged = []
    for field in dict.fromkeys(list(lower) + list(upper)):
        if field in lower and field in upper:
            merged.append(f"{field} between {lower[field]} and {upper[field]}")
        elif field in lower:
            merged.append(f"{field} from {lower[field]}")
        else:
            merged.append(f"{field} before {upper[field]}")
    return merged + others


def _verbatim(match: re.Match[str]) -> str:
    """A condition with no phrasing, shown as the query wrote it.

    Uglier than a phrase and better than an omission: a person reading it can see
    that something else applied, even if the wording is ours rather than theirs.
    """
    table = match.group("table")
    column = match.group("column")
    name = f"{table}.{column}" if table else column
    return f"{name} {' '.join(match.group('operator').split())} {match.group('value')}"


def _is_column_reference(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?", value))


def _excludes_deleted(sql: str) -> bool:
    return "isdeleted" in sql.lower()


def _deduplicated(items: list[str]) -> list[str]:
    """Order preserved. The scoped query repeats conditions the model already wrote."""
    seen = set()
    return [item for item in items if not (item in seen or seen.add(item))]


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


# What a database being absent or unreadable looks like, as opposed to a query being
# wrong. Matched on the message because every driver words it differently and none of
# them uses a distinct exception type for it.
_UNREACHABLE = (
    "unable to open database file",
    "no such file",
    "could not connect",
    "connection refused",
    "connection to server",
    "database is locked",
    "server closed the connection",
    "login failed",
    "does not exist",
)


def _is_unreachable(error: Exception) -> bool:
    """Whether the database could not be reached, rather than the query being wrong."""
    return any(marker in str(error).lower() for marker in _UNREACHABLE)


def _looks_like_a_query(sql: str) -> bool:
    """Whether the model wrote SQL at all, rather than prose about the question."""
    return sql.lstrip().upper().startswith(_SQL_OPENERS)


# A statement that begins somewhere after the start of the response.
_STATEMENT_START = re.compile(rf"\b(?:{'|'.join(_SQL_OPENERS)})\b", re.IGNORECASE)

# How much noise may sit in front of a statement before it stops being noise. A stray
# token is a decoding slip; a sentence is the model declining to answer, and those two
# need opposite treatment.
_MAX_NOISE = 24


def _trim_leading_noise(sql: str) -> str:
    """Drop a stray token in front of an otherwise valid statement.

    The model occasionally emits one junk token before the SQL. Asked
    "عندي كام تاسك إجمالاً؟" three times it produced the same correct query twice and
    "ibas SELECT COUNT(...)" once, and that third run was refused, because the check
    for whether the model wrote SQL at all requires the text to start with a keyword.
    A question that answers correctly two times in three is worse than one that always
    fails: the failure looks like the data rather than like a defect.

    Deliberately narrow. Prose in front of a statement is not noise, it is the model
    declining, and "This is a trick question. The database does not contain salary
    information. SQL: SELECT NULL" has to keep being refused rather than run. A
    preamble is treated as noise only when it is short and contains no sentence
    punctuation.
    """
    text_value = sql.lstrip()
    if _looks_like_a_query(text_value):
        return text_value

    match = _STATEMENT_START.search(text_value)
    if match is None:
        return text_value

    preamble = text_value[: match.start()].strip()
    if len(preamble) > _MAX_NOISE or any(mark in preamble for mark in ".!?:\n"):
        return text_value

    return text_value[match.start() :]


def _strip_code_fences(raw: str) -> str:
    text_value = raw.strip()
    if text_value.startswith("```"):
        lines = [line for line in text_value.splitlines() if not line.strip().startswith("```")]
        text_value = "\n".join(lines)
    if text_value.lower().startswith("sql:"):
        text_value = text_value[4:]
    return text_value.strip()
