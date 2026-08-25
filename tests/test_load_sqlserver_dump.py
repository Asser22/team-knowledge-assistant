"""Loading the SQL Server dump into the SQLite database the system reads.

The statistics test is the one that matters. Everything else about a rebuilt database
looks correct until a question is asked, and then the failure shows up as a bad answer
rather than as an error, which is the hardest kind to notice.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import load_sqlserver_dump

DUMP = """CREATE TABLE [dbo].[TaskGroups](
	[Id] [int] NOT NULL,
	[Title] [nvarchar](200) NULL,
	[IsDeleted] [bit] NULL,
	[TaskGroupCreatorId] [int] NULL
) ON [PRIMARY]
GO
INSERT [dbo].[TaskGroups] ([Id], [Title], [IsDeleted], [TaskGroupCreatorId]) VALUES (1, N'تاسك', 0, 901)
"""


def _load(tmp_path):
    dump = tmp_path / "dump.sql"
    dump.write_text(DUMP, encoding="utf-8")
    out = tmp_path / "loaded.db"
    load_sqlserver_dump.load(dump, out)
    return out


def test_the_rows_arrive(tmp_path):
    connection = sqlite3.connect(_load(tmp_path))
    assert connection.execute("SELECT COUNT(*) FROM TaskGroups").fetchone()[0] == 1
    connection.close()


def test_the_indexes_the_permission_scope_needs_are_created(tmp_path):
    connection = sqlite3.connect(_load(tmp_path))
    indexes = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")
    }
    connection.close()
    assert "ix_TaskGroups_TaskGroupCreatorId" in indexes


def test_the_loader_leaves_index_statistics_behind(tmp_path):
    """Without these the planner guesses, and one counting query took 18.5 seconds.

    Checked on the loaded database rather than by watching for an ANALYZE call,
    because what matters is that the statistics are present afterwards, however they
    were produced. When they are missing the counting path exceeds its 10 second
    budget, the question falls through to search, and the answer arrives with no
    number in it.
    """
    connection = sqlite3.connect(_load(tmp_path))
    tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    connection.close()
    assert "sqlite_stat1" in tables, "ANALYZE did not run, so the planner has no statistics"
