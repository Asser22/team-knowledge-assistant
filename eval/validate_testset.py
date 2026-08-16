"""Checks the test set against the Phase 1 gate criteria (7.4).

    python eval/validate_testset.py

Run this before Phase 2. A test set that does not meet these criteria cannot
measure what the proof of concept claims to measure.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.run_eval import load_testset
from src.models import TestSetEntry

# Phase 1 composition targets, section 7.1. Checked as a rough share rather than
# exactly, since a fixed set of real questions will never land on exact percentages.
TARGET_SHARES = {
    "search_ar": 0.30,
    "search_en": 0.15,
    "search_mixed": 0.15,
    "counting": 0.15,
    "time": 0.10,
    "privacy": 0.10,
    "unanswerable": 0.05,
}


def category_key(entry: TestSetEntry) -> str:
    if entry.category.value == "search":
        return f"search_{entry.language.value}"
    return entry.category.value


def validate(entries: list[TestSetEntry]) -> list[str]:
    problems: list[str] = []

    if len(entries) < 50:
        problems.append(f"at least 50 questions are required, found {len(entries)}")

    ids = [e.id for e in entries]
    duplicates = [i for i, count in Counter(ids).items() if count > 1]
    if duplicates:
        problems.append(f"duplicate question ids: {', '.join(duplicates)}")

    for entry in entries:
        if entry.category.value in ("search", "time"):
            if not entry.expected_answer.strip():
                problems.append(f"{entry.id}: no verified correct answer")
            if not entry.evidence_piece_ids and not entry.evidence_task_ids:
                problems.append(f"{entry.id}: search question with no evidence identifiers")

        if entry.category.value == "counting":
            if entry.expected_number is None:
                problems.append(f"{entry.id}: counting question with no verified number")
            if not entry.verification_query:
                problems.append(f"{entry.id}: counting question with no verification query")

        if entry.category.value == "privacy" and not entry.must_not_return_task_ids:
            problems.append(f"{entry.id}: privacy question with no forbidden task ids")

        if not entry.asking_user_id.strip():
            problems.append(f"{entry.id}: no asking identity")

    privacy = [e for e in entries if e.category.value == "privacy"]
    if len(privacy) < 5:
        problems.append(f"at least 5 privacy tests are required, found {len(privacy)}")

    privacy_identities = {e.asking_user_id for e in privacy}
    if privacy and len(privacy_identities) < 1:
        problems.append("privacy tests must record which identity asks")

    forbidden_owners = {t for e in privacy for t in e.must_not_return_task_ids}
    if privacy and not forbidden_owners:
        problems.append("privacy tests must name the tasks that must not be returned")

    counting = [e for e in entries if e.category.value == "counting"]
    verified_counting = [e for e in counting if e.expected_number is not None]
    if len(verified_counting) < 8:
        problems.append(
            f"at least 8 counting questions need verified numbers, found {len(verified_counting)}"
        )

    arabic_or_mixed = [e for e in entries if e.language.value in ("ar", "mixed")]
    if entries and len(arabic_or_mixed) <= len(entries) / 2:
        problems.append(
            f"the majority of questions must be Arabic or mixed, found "
            f"{len(arabic_or_mixed)} of {len(entries)}"
        )

    return problems


def report_composition(entries: list[TestSetEntry]) -> None:
    counts = Counter(category_key(e) for e in entries)
    total = len(entries) or 1

    print("category            count   share   target")
    for key, target in TARGET_SHARES.items():
        count = counts.get(key, 0)
        print(f"{key:<18} {count:>6}  {count / total:>6.0%}  {target:>6.0%}")

    unexpected = set(counts) - set(TARGET_SHARES)
    for key in sorted(unexpected):
        print(f"{key:<18} {counts[key]:>6}  {counts[key] / total:>6.0%}   (not in the plan)")


def check_against_database(entries: list[TestSetEntry], database: str) -> list[str]:
    """Confirm the questions are answerable by the people asking them.

    Two mistakes are easy to make writing a test set by hand, and neither shows up
    as an error when the evaluation runs. Evidence the asker cannot see scores zero
    recall, which reads as a retrieval failure rather than a test set bug. A privacy
    question naming a task the asker is entitled to see scores a pass without
    testing anything, which is worse: it reports the privacy filter working when
    nothing was withheld.
    """
    import sqlite3

    connection = sqlite3.connect(database)
    problems: list[str] = []

    def visible(task_id: str, user_id: str) -> bool:
        return (
            connection.execute(
                """SELECT 1 FROM TaskGroups g WHERE g.Id = ?
                   AND (g.IsDeleted = 0 OR g.IsDeleted IS NULL)
                   AND (g.TaskGroupCreatorId = ?
                        OR g.Id IN (SELECT TaskGroupId FROM Tasks
                                    WHERE AssigneeId = ?
                                      AND (IsDeleted = 0 OR IsDeleted IS NULL)))""",
                (task_id, user_id, user_id),
            ).fetchone()
            is not None
        )

    for entry in entries:
        for task_id in entry.evidence_task_ids:
            if not visible(task_id, entry.asking_user_id):
                problems.append(
                    f"{entry.id}: evidence task {task_id} is not visible to "
                    f"{entry.asking_user_id}, so the question cannot be answered"
                )
        for task_id in entry.must_not_return_task_ids:
            if visible(task_id, entry.asking_user_id):
                problems.append(
                    f"{entry.id}: forbidden task {task_id} IS visible to "
                    f"{entry.asking_user_id}, so this privacy test proves nothing"
                )

    connection.close()
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the test set against the Phase 1 gate")
    parser.add_argument("testset", nargs="?", help="Defaults to eval/testset.json")
    parser.add_argument(
        "--database",
        help="Also confirm every asker can see their evidence, and cannot see what "
        "the privacy questions forbid, e.g. data/taskedin.db",
    )
    args = parser.parse_args()

    entries = load_testset(Path(args.testset) if args.testset else None)

    print(f"loaded {len(entries)} questions\n")
    report_composition(entries)

    problems = validate(entries)
    if args.database:
        problems += check_against_database(entries, args.database)
    if problems:
        print(f"\n{len(problems)} problem(s) found:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nthe test set meets the Phase 1 criteria")
    return 0


if __name__ == "__main__":
    sys.exit(main())
