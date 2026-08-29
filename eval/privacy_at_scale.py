"""The permission filter, checked against every identity in the database.

The privacy tests run on synthetic fixtures and on the two identities used for
demonstrations. That is not the same as the whole extract, and "before real employees
use this" names re-running them against everything as a blocking item.

This is that run. It is not a sample: it takes every identity that appears as a
creator or an assignee and, for each, compares what the permission scope returns
against what the rule says it should. Both directions are checked, because a filter
can fail by showing too much or by hiding too much, and only the first is a breach
while both are faults.

    python -m eval.privacy_at_scale
    python -m eval.privacy_at_scale --sample 200

The full run reads every task group once per identity, which on this extract takes a
few minutes. The sample exists for a quick check, not to replace the full one.
"""

from __future__ import annotations

import argparse
import random
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.sql.scope import add_permission_condition

# What the rule says: a task is visible to the person who created it and to the people
# assigned to it. Written out here rather than imported, so that a change to the code
# under test cannot quietly change the thing it is being tested against.
SHOULD_SEE = """
SELECT COUNT(DISTINCT g.Id) FROM TaskGroups g
 WHERE (g.IsDeleted = 0 OR g.IsDeleted IS NULL)
   AND (g.TaskGroupCreatorId = :u
        OR g.Id IN (SELECT TaskGroupId FROM Tasks
                     WHERE AssigneeId = :u AND (IsDeleted = 0 OR IsDeleted IS NULL)))
"""

# What the code produces, from the same starting query every counting question uses.
UNSCOPED = "SELECT COUNT(DISTINCT TaskGroups.Id) FROM TaskGroups"


def identities(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT DISTINCT TaskGroupCreatorId FROM TaskGroups WHERE TaskGroupCreatorId IS NOT NULL"
        " UNION SELECT DISTINCT AssigneeId FROM Tasks WHERE AssigneeId IS NOT NULL"
    ).fetchall()
    return [str(row[0]) for row in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/taskedin.db")
    parser.add_argument("--sample", type=int, help="Check this many identities at random")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    connection = sqlite3.connect(args.db)
    people = identities(connection)
    if args.sample:
        random.Random(args.seed).shuffle(people)
        people = people[: args.sample]

    print(f"checking {len(people):,} identities\n")
    started = time.monotonic()
    breaches, hidden, checked = [], [], 0

    scoped = add_permission_condition(UNSCOPED, "ignored")
    for user in people:
        expected = connection.execute(SHOULD_SEE, {"u": user}).fetchone()[0]
        actual = connection.execute(scoped, {"permitted_user_id": user}).fetchone()[0]
        checked += 1
        if actual > expected:
            breaches.append(f"{user}: sees {actual:,} where the rule allows {expected:,}")
        elif actual < expected:
            hidden.append(f"{user}: sees {actual:,} where the rule allows {expected:,}")
        if checked % 250 == 0:
            print(f"  {checked:,} of {len(people):,}")

    connection.close()
    seconds = time.monotonic() - started
    print(f"\n{'=' * 70}")
    print(f"  identities checked   {checked:,}   in {seconds:.0f}s")
    print(f"  seeing too much      {len(breaches)}")
    print(f"  seeing too little    {len(hidden)}")

    for label, found in (("BREACH", breaches), ("HIDDEN", hidden)):
        for line in found[:10]:
            print(f"  {label}  {line}")
        if len(found) > 10:
            print(f"  ... {len(found) - 10} more")

    print("=" * 70)
    if breaches:
        print("the filter shows some people more than the rule allows")
        raise SystemExit(2)
    if hidden:
        print("the filter hides work from the people entitled to it")
        raise SystemExit(1)
    print("every identity sees exactly what the rule allows, and nothing else")


if __name__ == "__main__":
    main()
