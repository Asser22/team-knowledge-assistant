"""Whether the answers agree with each other.

Every count this system produces can be correct on its own and the set of them still
be nonsense. The demonstration that prompted this file reported 622 completed tasks
for somebody holding 238, and both numbers were arithmetically right for the queries
that ran. What was wrong was the relationship between them, and no per-question metric
looks at relationships.

So this asks the same question several ways, and asks related questions, and checks
what must hold between the answers:

  a person cannot complete more tasks than are assigned to them
  neither assigned nor created can exceed what they can see
  the same question in English and in Arabic returns the same number
  wording a question differently does not change its answer

The last two matter more than they look. A system that answers "how many have I
completed" and "أنا خلصت كام تاسك" differently is not wrong once, it is unreliable,
and the person watching cannot tell which of the two to believe.

Identities come from the data rather than being named here, so this runs against any
loaded extract.

    python -m eval.consistency
    python -m eval.consistency --users <id> <id>
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine

from scripts import identities
from src.sql import counting

# Groups of phrasings that must all produce the same answer. The point is the
# variation: the auxiliary verb in "i have created" once changed the answer by 800
# tasks, and the only thing that revealed it was asking the same question twice.
EQUIVALENT = {
    "assigned": [
        "how many tasks are assigned to me",
        "how many tasks assigned to me",
        "كام تاسك مسند ليا؟",
    ],
    "completed": [
        "how many tasks have I completed",
        "how many tasks i have completed",
        "how many tasks did I complete",
        "أنا خلصت كام تاسك؟",
        "أنا خلصت كام تاسك لحد دلوقتي",
        # Other verbs for finishing. Only خلصت was written down, so only خلصت was
        # recognised, and "كام مهمه انا انجزت" answered 2,665 where the English
        # phrasing answered 1,731. The same question in two languages must not give
        # two answers, and neither must the same question in one.
        "كام مهمه انا انجزت",
        "كام تاسك نفذت",
        "كام تاسك انهيت",
    ],
    "created": [
        "how many tasks i have created",
        "how many tasks did i create",
        "how many tasks I created",
        "كام تاسك أنا اللى أنشأتها؟",
    ],
    "visible": [
        "how many tasks do I have",
        "عندي كام تاسك إجمالاً؟",
    ],
    # Obligation. This group is the mirror of "completed": both mean work assigned to
    # the person, one finished and one not, and only the first was written down. "How
    # many tasks do I have to do" returned everything unfinished the person could see,
    # 13,073 where the answer was 718.
    "still owed": [
        "how many tasks do I have to do",
        "how many tasks i have to do",
        "how many tasks are assigned to me and not finished",
        "كام تاسك لسه عليا؟",
    ],
    # Loose possession, kept in its own group rather than merged with the one above.
    # "My tasks" means everything the person can see, which is a different and larger
    # question than what is assigned to them, and the criteria line says which was
    # counted. What must hold is that these agree with each other: the same idea
    # phrased two ways once returned 13,073 and 13,075, because one query excluded
    # Cancelled as well as Completed and the other did not.
    "mine unfinished": [
        "how many of my tasks are not done yet",
        "how many of my tasks are not completed",
        "how many of the tasks I can see are unfinished",
    ],
}


def ask(engine, question: str, user: str, today: date):
    result = counting.answer_counting_question(engine, question, user, today=today)
    if result.rejected_reason:
        return None, result.rejected_reason
    value = result.single_number
    # Counts are whole. Printing 2277.0 beside 2277 invites the reader to wonder
    # whether the two are the same answer, which is the opposite of the point here.
    if value is not None and float(value).is_integer():
        value = int(value)
    return value, result.criteria


def check_user(engine, user: str, today: date) -> list[str]:
    """Returns the failures found, empty when everything held."""
    failures = []
    answers: dict[str, float | None] = {}

    for name, phrasings in EQUIVALENT.items():
        seen: dict[float | None, list[str]] = {}
        for question in phrasings:
            started = time.monotonic()
            value, note = ask(engine, question, user, today)
            print(f"  {value!s:>10}  {time.monotonic() - started:4.0f}s  {question}")
            if value is None:
                failures.append(f"{name}: {question!r} produced no number ({note})")
                continue
            seen.setdefault(value, []).append(question)
        if len(seen) > 1:
            spread = "; ".join(f"{v} from {qs[0]!r}" for v, qs in seen.items())
            failures.append(f"{name}: the same question answered differently: {spread}")
        if seen:
            answers[name] = next(iter(seen))

    assigned, completed = answers.get("assigned"), answers.get("completed")
    created, visible = answers.get("created"), answers.get("visible")
    owed = answers.get("still owed")

    def relation(description: str, holds: bool | None):
        if holds is None:
            return
        print(("  ok    " if holds else "  FAIL  ") + description)
        if not holds:
            failures.append(description)

    relation(
        f"completed ({completed}) must not exceed assigned ({assigned})",
        None if assigned is None or completed is None else completed <= assigned,
    )
    relation(
        f"assigned ({assigned}) must not exceed visible ({visible})",
        None if assigned is None or visible is None else assigned <= visible,
    )
    relation(
        f"created ({created}) must not exceed visible ({visible})",
        None if created is None or visible is None else created <= visible,
    )
    # The one that ties the set together. Work assigned to somebody is either finished
    # or it is not, so these two have to add up, and a violation means one of the four
    # numbers is answering a different question from the others.
    relation(
        f"completed ({completed}) plus still owed ({owed}) must equal assigned ({assigned})",
        None if None in (completed, owed, assigned) else completed + owed == assigned,
    )
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="sqlite:///data/taskedin.db")
    parser.add_argument("--users", nargs="*", help="Defaults to the three busiest")
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()

    engine = create_engine(args.db)
    users = args.users or identities.busiest(engine, wanted=3)
    today = date.fromisoformat(args.today)

    all_failures = []
    for user in users:
        print(f"\n{'=' * 74}\nasking as {user}\n")
        found = check_user(engine, user, today)
        all_failures.extend(f"[{user}] {failure}" for failure in found)

    print(f"\n{'=' * 74}")
    if all_failures:
        print(f"{len(all_failures)} inconsistencies:\n")
        for failure in all_failures:
            print(f"  {failure}")
        raise SystemExit(1)
    print(f"every answer agreed with every other, across {len(users)} identities")


if __name__ == "__main__":
    main()
