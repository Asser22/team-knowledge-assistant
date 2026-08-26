"""Query timeout tests, the last item of Appendix F.4.

Blocking, like the rest of the safety tests. A timeout that silently does nothing
is worse than no timeout, because it looks like a control that is present.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DatabaseError

from src.sql import timeout

# A recursive query that counts to a very large number. It does no I/O and touches
# no table, so what it measures is purely whether execution gets interrupted.
SLOW_QUERY = """
WITH RECURSIVE counter(n) AS (
    SELECT 1
    UNION ALL
    SELECT n + 1 FROM counter WHERE n < 100000000
)
SELECT COUNT(*) FROM counter
"""


@pytest.fixture
def sqlite_engine():
    return create_engine("sqlite://")


def test_a_query_exceeding_the_timeout_is_cancelled(sqlite_engine):
    started = time.monotonic()

    with sqlite_engine.connect() as connection:  # noqa: SIM117
        with timeout.query_timeout(connection, seconds=0.5):
            with pytest.raises(DatabaseError) as raised:
                connection.execute(text(SLOW_QUERY)).fetchall()

    elapsed = time.monotonic() - started

    assert timeout.is_timeout_error(raised.value), f"cancelled for the wrong reason: {raised.value}"
    # It stopped near the deadline rather than running to completion, which would
    # take minutes.
    assert elapsed < 10, f"the query ran for {elapsed:.1f}s despite a 0.5s timeout"


def test_a_fast_query_is_not_affected_by_the_timeout(sqlite_engine):
    with sqlite_engine.connect() as connection, timeout.query_timeout(connection, seconds=10):
        result = connection.execute(text("SELECT 1")).scalar()

    assert result == 1


def test_the_handler_is_removed_so_later_queries_are_not_affected(sqlite_engine):
    """A progress handler left attached would abort every later query on the
    pooled connection, long after its deadline passed."""
    with sqlite_engine.connect() as connection:
        with timeout.query_timeout(connection, seconds=0.2):
            connection.execute(text("SELECT 1")).scalar()

        time.sleep(0.3)  # the old deadline is now well in the past

        # The same connection must still work normally.
        assert connection.execute(text("SELECT 2")).scalar() == 2


def test_the_handler_is_removed_even_when_the_query_is_cancelled(sqlite_engine):
    with sqlite_engine.connect() as connection:
        with timeout.query_timeout(connection, seconds=0.3):  # noqa: SIM117
            with pytest.raises(DatabaseError):
                connection.execute(text(SLOW_QUERY)).fetchall()

        assert connection.execute(text("SELECT 3")).scalar() == 3


def test_an_unhandled_dialect_does_not_crash(monkeypatch, sqlite_engine):
    """An engine we have not specifically handled loses only the time limit. The
    row limit and the read only account still apply."""
    with sqlite_engine.connect() as connection:
        monkeypatch.setattr(connection.engine.dialect, "name", "some_other_database")
        with timeout.query_timeout(connection, seconds=1):
            assert connection.execute(text("SELECT 1")).scalar() == 1


@pytest.mark.parametrize(
    "message",
    [
        "interrupted",
        "canceling statement due to statement timeout",
        "QueryCanceled: statement timeout",
    ],
)
def test_driver_cancellation_messages_are_recognised(message):
    assert timeout.is_timeout_error(RuntimeError(message))


def test_an_ordinary_error_is_not_mistaken_for_a_timeout():
    assert not timeout.is_timeout_error(RuntimeError("no such column: nonsense"))


# A runaway query of the shape a model could plausibly produce: joins with no join
# condition, multiplying out to hundreds of millions of rows, with a per-row
# expression so the database cannot shortcut the count. Left alone it runs for
# many minutes. It passes every other safety check, which is the point: only the
# timeout stops it.
_ALIASES = "abcdef"
RUNAWAY_COUNT = (
    "SELECT COUNT(*) FROM TaskGroups "
    + " ".join(f"JOIN Tasks {alias} ON 1=1" for alias in _ALIASES)
    + " WHERE "
    + " || ".join(f"{alias}.StateReason" for alias in _ALIASES)
    + " LIKE '%zzz%'"
)
# StateReason rather than AssigneeId, which this used until identity columns became
# comparable only against our own bind parameter. The point of the query is that it is
# slow while passing every other check, so it must not trip a different one.


def test_the_counting_path_reports_a_cancelled_query_rather_than_a_wrong_number(monkeypatch):
    """A cancelled count must not silently become zero. Zero is a number a person
    would believe."""
    from src.sql import counting
    from tests.fixtures.build_test_db import build_test_db

    engine = build_test_db()
    monkeypatch.setattr(counting.config, "get", _timeout_of(1.0))

    started = time.monotonic()
    result = counting.answer_counting_question(
        engine, "how many task assignments are there?", "user_alice", generated_sql=RUNAWAY_COUNT
    )
    elapsed = time.monotonic() - started

    assert not result.succeeded, "the runaway query was not stopped"
    assert "cancelled" in (result.rejected_reason or "")
    assert result.single_number is None, "a cancelled count must not report a number"
    assert elapsed < 30, f"the query ran for {elapsed:.1f}s despite a 1s timeout"


def test_a_normal_count_still_succeeds_with_the_timeout_in_place(monkeypatch):
    from src.sql import counting
    from tests.fixtures.build_test_db import build_test_db

    engine = build_test_db()
    monkeypatch.setattr(counting.config, "get", _timeout_of(10.0))

    result = counting.answer_counting_question(
        engine,
        "how many tasks?",
        "user_alice",
        generated_sql="SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups",
    )

    assert result.succeeded
    assert result.single_number == 10


def _timeout_of(seconds: float):
    """Config lookup with the SQL timeout overridden, everything else untouched."""
    from src import config

    real_get = config.get

    def fake_get(*keys, default=None):
        if keys == ("sql", "timeout_seconds"):
            return seconds
        return real_get(*keys, default=default)

    return fake_get
