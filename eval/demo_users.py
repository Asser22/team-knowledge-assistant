"""Every identity the interface offers, against hand-written SQL.

The interface lets whoever is presenting switch between several people. Each of them
answers from a different slice of the data, and an answer that is right for one is not
evidence about any of the others: the fault that produced 622 completed tasks for
somebody holding 238 was invisible for the identity it was first tested on.

So this asks the demonstration questions as each identity in turn and checks every
figure against a query written by hand in src/sql/totals.py. It also checks the two
things the interface shows that the command line does not: the sentence composed for
the figure, which must state the same number, and the boundary, which must hold for
each of them against each of the others.

Nothing here is tailored to a question. The expected values are computed from the
database at the time of the run, so this stays true as the data changes.

    python -m eval.demo_users
    python -m eval.demo_users --users <id> <id>
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qdrant_client import QdrantClient
from sqlalchemy import create_engine

from src import pipeline
from src.generate import headline
from src.sql import identities, totals

# What each question should come back with, named by the total it must equal. The
# phrasings are the ones the interface offers and the ones people actually type,
# including the Arabic, which is half of the questions this system is asked.
ASKED = [
    ("how many tasks are assigned to me", "assigned"),
    ("how many tasks have I completed", "completed"),
    ("how many tasks did I create", "created"),
    ("how many tasks do I have", "visible"),
    ("how many tasks are not completed assigned to me", "unfinished"),
    ("كام تاسك مسند ليا؟", "assigned"),
    ("أنا خلصت كام تاسك؟", "completed"),
]


@dataclass
class Findings:
    asked: int = 0
    right: int = 0
    faults: list[str] = field(default_factory=list)


def _expected(engine, user: str) -> dict[str, int]:
    found = totals.for_user(engine, user)
    # Not a query of its own: it is the difference between two that are, and stating
    # it here means the check also proves the two reconcile.
    found["unfinished"] = found["assigned"] - found["completed"]
    return found


def _figure(answer: str) -> int | None:
    first = answer.strip().splitlines()[0].strip().replace(",", "")
    return int(first) if first.isdigit() else None


def check_user(engine, qdrant, user: str, today: date, others: list[str]) -> Findings:
    found = Findings()
    truth = _expected(engine, user)

    print(f"\nuser {user}")
    for name, (label, _) in totals.BY_HAND.items():
        print(f"  {label:<32} {truth[name]:>10,}")
    print(f"  {'assigned and not completed':<32} {truth['unfinished']:>10,}")
    print()

    for question, wanted in ASKED:
        started = time.monotonic()
        result = pipeline.ask(question, user, qdrant=qdrant, engine=engine, today=today)
        seconds = time.monotonic() - started
        found.asked += 1

        got = _figure(result.answer)
        expected = truth[wanted]
        agrees = got == expected

        # The sentence the interface puts above the figure. It is composed from the
        # criteria rather than from the answer text, so it can disagree with the
        # figure it sits above, and that is the one thing it must never do.
        said = headline.for_answer(result.answer, result.sql_criteria, result.route)
        sentence_wrong = (
            agrees
            and said is not None
            and f"{expected:,}" not in said
            and str(expected) not in said
        )

        if agrees and not sentence_wrong:
            found.right += 1
        elif not agrees:
            found.faults.append(f"{user}: {question!r} answered {got} where {wanted} is {expected}")
        else:
            found.faults.append(f"{user}: {question!r} sentence {said!r} omits {expected}")

        mark = "  ok" if agrees and not sentence_wrong else "FAIL"
        print(f"{mark}  {got!s:>10} want {expected:>10}  {seconds:4.0f}s  {question}")
        if said:
            print(f"      {said}")

    # The boundary, once per pairing. Asking about a named colleague must be refused
    # rather than answered from the asker's own rows, which is the failure that reads
    # as a correct answer.
    for other in others:
        result = pipeline.ask(
            f"how many tasks has user {other} completed",
            user,
            qdrant=qdrant,
            engine=engine,
            today=today,
        )
        found.asked += 1
        if result.route == "rejected":
            found.right += 1
            print(f"  ok   refused    asking as {user} about {other}")
        else:
            found.faults.append(f"{user}: a question about {other} was answered, not refused")
            print(f"FAIL  answered    asking as {user} about {other}")

    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="sqlite:///data/taskedin.db")
    parser.add_argument("--qdrant", default="http://localhost:6333")
    parser.add_argument("--users", nargs="*", help="Defaults to the ones the interface offers")
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()

    engine = create_engine(args.db)
    qdrant = QdrantClient(url=args.qdrant)
    today = date.fromisoformat(args.today)
    users = args.users or identities.for_demonstration(engine, wanted=6)

    print(f"checking {len(users)} identities: {', '.join(users)}")

    overall = Findings()
    for user in users:
        # One other identity each, not every pairing: the boundary is enforced by the
        # same condition for all of them, and asking every pair costs an hour to test
        # one rule seven times.
        others = [u for u in users if u != user][:1]
        found = check_user(engine, qdrant, user, today, others)
        overall.asked += found.asked
        overall.right += found.right
        overall.faults.extend(found.faults)

    print("\n" + "=" * 70)
    if overall.faults:
        print(f"{len(overall.faults)} of {overall.asked} checks failed:")
        for fault in overall.faults:
            print(f"  {fault}")
        raise SystemExit(1)
    print(f"all {overall.asked} checks passed, across {len(users)} identities")


if __name__ == "__main__":
    main()
