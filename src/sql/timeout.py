"""Cancelling queries that run too long, design doc 10.3.

A row limit bounds how much a query returns. A timeout bounds how long it may
spend getting there, which is the other half of the control: a query that scans
the whole task history without returning anything still blocks a connection.

Both engines the proof of concept uses are covered. PostgreSQL has a built in
statement timeout. SQLite has none, so the deadline is enforced with a progress
handler, which the driver calls periodically during execution and which aborts
the statement when it returns non-zero. Without this the control would silently
do nothing on the SQLite database that stands in for the task database until the
real connection exists.
"""

from __future__ import annotations

import time
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.engine import Connection

# How many SQLite virtual machine instructions pass between deadline checks. Small
# enough that a runaway query is stopped promptly, large enough that the check
# costs nothing measurable on a normal query.
_SQLITE_INSTRUCTIONS_PER_CHECK = 1000


class QueryTimeout(RuntimeError):
    """Raised when a query is cancelled for exceeding its time limit."""


@contextmanager
def query_timeout(connection: Connection, seconds: float):
    """Apply a time limit to queries run on this connection inside the block."""
    dialect = connection.engine.dialect.name

    if dialect == "postgresql":
        connection.execute(text(f"SET LOCAL statement_timeout = {int(seconds * 1000)}"))
        yield
        return

    if dialect == "sqlite":
        with _sqlite_timeout(connection, seconds):
            yield
        return

    # An engine we have not specifically handled. The row limit and the read only
    # account still apply; only the time limit is missing, and pretending
    # otherwise would be worse than saying so.
    yield


@contextmanager
def _sqlite_timeout(connection: Connection, seconds: float):
    raw = connection.connection.driver_connection

    # Every SQLite driver we expect provides this, but a driver that does not must
    # not break the query. The row limit and the read only account still apply.
    if not hasattr(raw, "set_progress_handler"):
        yield
        return

    deadline = time.monotonic() + seconds

    def abort_if_over_deadline() -> int:
        return 1 if time.monotonic() > deadline else 0

    raw.set_progress_handler(abort_if_over_deadline, _SQLITE_INSTRUCTIONS_PER_CHECK)
    try:
        yield
    finally:
        # Always detach the handler, or every later query on this pooled
        # connection keeps checking a deadline that has long passed.
        raw.set_progress_handler(None, 0)


def is_timeout_error(exception: BaseException) -> bool:
    """True when a driver exception is a cancellation rather than a real error.

    Each driver reports it differently, so the text is matched rather than the
    exception type.
    """
    message = str(exception).lower()
    return any(
        marker in message
        for marker in ("interrupted", "statement timeout", "canceling statement", "query timeout")
    )
