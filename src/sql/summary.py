"""A person's own numbers, from fixed queries, for the question that has no shape.

"How is my work going", "give me an overview", "what is my status". These have no
single answer to look up, so they went to the search path, which read task
descriptions for three minutes and reported that there is no information about how
your work is going.

There is, and it is the same information every other counting question returns. The
queries here are written by hand rather than generated, so this cannot disagree with
itself, cannot be slow, and cannot be scoped wrongly: the permission condition is part
of each statement and the only parameter is the asker's own identifier.

It is also the fastest honest thing this system does, which matters when the question
is the one somebody asks first.
"""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.router import question_text

_ASKS_FOR_AN_OVERVIEW = re.compile(
    r"\bhow\s+(?:is|are|s)\s+(?:my|the)\s+(?:work|workload|tasks?|things?)\b"
    r"|\bhow\s+am\s+i\s+doing\b"
    r"|\b(?:give|show|send)\s+me\s+(?:an?\s+)?(?:overview|summary|status|snapshot|breakdown)\b"
    # The same request phrased as a need or a want, which is how people actually write
    # it: "I need a breakdown of everything assigned to me showing how many are done
    # and how many are left" spent 118 seconds in the search path.
    r"|\b(?:need|want|like)\s+(?:a|an|the)\s+(?:overview|summary|breakdown|snapshot"
    r"|picture|rundown)\b"
    r"|\b(?:a|the)\s+breakdown\s+of\s+(?:everything|all|my)\b"
    r"|\bwhat\s+is\s+my\s+(?:status|workload|situation)\b"
    # "Summarise my work" is the overview. "Summarise my five most recent tasks" is a
    # request for a list of five tasks, and answering it with the overview replaced a
    # bounded list with five totals nobody asked for.
    r"|\bsummar(?:y|ise|ize)\s+my\s+(?:work|workload|situation|status|tasks?\s*$|tasks?\s*[.?!])"
    r"|\bwhere\s+do\s+i\s+stand\b"
    r"|شغلي\s+عامل\s+ايه|ايه\s+اخبار\s+شغلي|اعملي\s+ملخص|ملخص\s+شغلي",
    re.IGNORECASE | re.UNICODE,
)

_VISIBLE = (
    "(g.TaskGroupCreatorId = :u OR g.Id IN (SELECT TaskGroupId FROM Tasks "
    "WHERE AssigneeId = :u AND (IsDeleted = 0 OR IsDeleted IS NULL))) "
    "AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)"
)
_LIVE_TASK = "(t.IsDeleted = 0 OR t.IsDeleted IS NULL)"

_FIGURES: tuple[tuple[str, str], ...] = (
    (
        "assigned to you",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        f"WHERE t.AssigneeId = :u AND {_LIVE_TASK} AND {_VISIBLE}",
    ),
    (
        "of those, completed",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        f"JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :u "
        f"AND s.Title = 'Completed' AND {_LIVE_TASK} AND {_VISIBLE}",
    ),
    (
        "of those, still to do",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g JOIN Tasks t ON t.TaskGroupId = g.Id "
        f"JOIN TaskStates s ON s.Id = t.TaskStateId WHERE t.AssigneeId = :u "
        f"AND s.Title <> 'Completed' AND {_LIVE_TASK} AND {_VISIBLE}",
    ),
    (
        "created by you",
        "SELECT COUNT(*) FROM TaskGroups g WHERE g.TaskGroupCreatorId = :u "
        "AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)",
    ),
    (
        "everything you can see",
        f"SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g WHERE {_VISIBLE}",
    ),
)


def asks_for_an_overview(question: str) -> bool:
    return bool(_ASKS_FOR_AN_OVERVIEW.search(question_text.for_matching(question)))


def workload(engine: Engine, user_id: str) -> str:
    """The person's own figures, each from a query written here rather than generated."""
    lines = []
    with engine.connect() as connection:
        for label, statement in _FIGURES:
            value = connection.execute(text(statement), {"u": user_id}).scalar() or 0
            lines.append(f"  {label:<24} {value:>8,}")

    return (
        "Your work, as the task records have it:\n\n"
        + "\n".join(lines)
        + "\n\nCompleted and still to do add up to what is assigned to you. "
        "Everything you can see is wider than both, because it includes tasks you "
        "created for other people to carry out.\n\n"
        "Ask about any one of these for the tasks behind it."
    )
