"""Counting accuracy on its own, without a full evaluation run.

    python -m scripts.check_counting

The counting path is one model call per question followed by a database query, so all
ten counting questions can be measured in a couple of minutes rather than inside a
fifty minute run that also retrieves, generates and judges. That matters when the
thing being changed is the SQL prompt: a change there can only affect these ten, and
waiting an hour to see the effect on ten questions makes the loop too slow to iterate.

It reports the generated query for every failure, because the number alone never says
why. Every expected value is re-derived from the database through the test set's own
verification_query, so a disagreement between the two is reported as a broken test set
rather than a broken system.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine

from src.sql import counting


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure counting accuracy on its own")
    parser.add_argument("--database", default="data/taskedin.db")
    parser.add_argument("--testset", default="eval/testset.json")
    parser.add_argument("--model", help="Override the SQL generation model")
    args = parser.parse_args()

    if args.model:
        from src import config

        config.override("models.sql_generation", args.model)

    raw = json.loads(Path(args.testset).read_text(encoding="utf-8"))
    questions = raw["questions"] if isinstance(raw, dict) else raw
    entries = [q for q in questions if q.get("category") == "counting"]
    if not entries:
        print("no counting questions in the test set")
        return 1

    engine = create_engine(f"sqlite:///{args.database}")
    verifier = sqlite3.connect(args.database)

    correct = 0
    failures = []

    for entry in entries:
        expected = entry["expected_number"]

        # The test set is checked before the system is. An expected number that no
        # longer re-derives means the data changed underneath, and every result below
        # would be measured against a stale figure.
        if entry.get("verification_query"):
            rederived = verifier.execute(entry["verification_query"]).fetchone()[0]
            if rederived != expected:
                failures.append(
                    (entry["id"], expected, f"TEST SET STALE: re-derives to {rederived}", "")
                )
                continue

        result = counting.answer_counting_question(
            engine, entry["question"], entry["asking_user_id"]
        )
        actual = result.single_number

        if actual is not None and int(actual) == int(expected):
            correct += 1
            print(f"  {entry['id']}  {expected:>8}  ok")
        else:
            got = result.rejected_reason or (int(actual) if actual is not None else "no number")
            print(f"  {entry['id']}  {expected:>8}  GOT {got}")
            failures.append((entry["id"], expected, got, result.sql_generated))

    total = len(entries)
    print(f"\ncounting accuracy: {correct}/{total} = {correct / total:.2f}   target 0.85")

    if failures:
        print("\nthe queries behind the failures:")
        for qid, expected, got, sql in failures:
            print(f"\n{qid}: expected {expected}, got {got}")
            if sql:
                print(f"  {sql}")

    return 0 if correct / total >= 0.85 else 1


if __name__ == "__main__":
    raise SystemExit(main())
