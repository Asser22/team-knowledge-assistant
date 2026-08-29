"""The database is opened so that writing to it is impossible.

`safety` refuses any statement that is not a SELECT, and until now that check was the
only reason no write had ever reached the database. That makes every write one
bypassed regular expression away, which is a poor answer to "what stops it" when
somebody at a demonstration types "drop the tasks table".
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from src.sql.connect import read_only_engine, read_only_url


def test_a_sqlite_url_is_rewritten_to_open_read_only():
    assert read_only_url("sqlite:///data/taskedin.db") == (
        "sqlite:///file:data/taskedin.db?mode=ro&uri=true"
    )


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///:memory:",
        "mssql+pyodbc://server/database",
        "sqlite:///file:already.db?mode=ro&uri=true",
    ],
)
def test_a_url_this_cannot_make_read_only_is_left_alone(url):
    """A proof of concept that will not start is worse than one whose second line of
    defence is missing on an engine nobody is using yet. The blocklist still applies."""
    assert read_only_url(url) == url


def test_the_driver_refuses_the_write_not_only_our_own_check(tmp_path):
    """The guarantee has to hold without src.sql.safety being involved at all."""
    path = tmp_path / "probe.db"
    from sqlalchemy import create_engine

    writable = create_engine(f"sqlite:///{path}")
    with writable.connect() as connection:
        connection.execute(text("CREATE TABLE TaskGroups (Id INTEGER)"))
        connection.commit()

    engine = read_only_engine(f"sqlite:///{path}")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM TaskGroups")).scalar() == 0
        with pytest.raises(OperationalError):
            connection.execute(text("DROP TABLE TaskGroups"))
        with pytest.raises(OperationalError):
            connection.execute(text("INSERT INTO TaskGroups (Id) VALUES (1)"))
