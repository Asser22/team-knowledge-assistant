"""Picking an identity to demonstrate with, without naming one in the code.

The demonstration tools need somebody to ask as. Writing a real employee number into
a tracked file puts an identifier from the source system into version control, and
this project does not carry source data of any kind. Reading it from the database
instead keeps the repository free of identifiers and has the better property anyway:
the tools work on whatever data is loaded, rather than on one particular extract.

The identity chosen is the one with the most completed work. See the note on the
query below for why that is not the same as the busiest person, and why the
difference matters.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

# Ranked by finished work rather than by volume, because the two pick different
# people and only one of them demonstrates anything. The most prolific creator here
# has 20,000 task groups and no assignments; the busiest assignee has 19,665
# assignments and nothing completed. Both answer zero to most questions, correctly,
# and zero is hard to tell apart from broken when somebody is watching.
#
# Someone with a real history of finished work exercises every question worth asking:
# what is assigned, what is done, what is left, when it started.
_BUSIEST = """
    SELECT t.AssigneeId AS id, COUNT(DISTINCT t.TaskGroupId) AS n
      FROM Tasks t
      JOIN TaskGroups g ON g.Id = t.TaskGroupId
      JOIN TaskStates s ON s.Id = t.TaskStateId
     WHERE s.Title = 'Completed'
       AND (t.IsDeleted = 0 OR t.IsDeleted IS NULL)
       AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)
       AND t.AssigneeId IS NOT NULL
     GROUP BY t.AssigneeId
     ORDER BY n DESC
     LIMIT :wanted
"""


def busiest(engine: Engine, wanted: int = 2) -> list[str]:
    """The identities with the most completed work, most active first."""
    with engine.connect() as connection:
        rows = connection.execute(text(_BUSIEST), {"wanted": wanted}).fetchall()
    return [str(row[0]) for row in rows]


def default_identity(engine: Engine) -> str:
    """One identity to ask as when none was given on the command line."""
    found = busiest(engine, wanted=1)
    if not found:
        raise SystemExit(
            "no identities in the database. Load it first with "
            "python -m scripts.load_sqlserver_dump"
        )
    return found[0]


def second_identity(engine: Engine) -> str | None:
    """A different identity, for showing that the same question answers differently."""
    found = busiest(engine, wanted=2)
    return found[1] if len(found) > 1 else None
