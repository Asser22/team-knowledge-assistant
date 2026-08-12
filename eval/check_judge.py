"""Checks the judge model's scoring against your own, Phase 3 Step 4.

    python eval/check_judge.py --results eval/results/2026-08-20-baseline.json

The plan requires checking the judge's judgement against your own on 10 answers
before trusting the numbers. This prints the material for that check: the
question, the answer, the judge's score, and space to record your own. Then it
reports how often you and the judge agreed.

Disagreement on more than two or three of ten means the numbers cannot be trusted
and the judge prompt needs work, or a different judge model is needed.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.run_eval import load_testset

SCORE_WORDS = {"1": 1.0, "c": 1.0, "0.5": 0.5, "p": 0.5, "0": 0.0, "w": 0.0}


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the judge against your own scoring")
    parser.add_argument("--results", required=True, help="A results file from run_eval.py")
    parser.add_argument("--testset", help="Path to the test set, defaults to eval/testset.json")
    parser.add_argument("--count", type=int, default=10, help="How many answers to review")
    parser.add_argument("--seed", type=int, default=0, help="Fix which answers are reviewed")
    parser.add_argument("--output", help="Where to write the record of this check")
    args = parser.parse_args()

    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    entries = {e.id: e for e in load_testset(Path(args.testset) if args.testset else None)}

    scored = [q for q in results["per_question"] if q["id"] in entries]
    if not scored:
        raise SystemExit("no per question results matched the test set")

    random.seed(args.seed)
    sample = random.sample(scored, min(args.count, len(scored)))

    print(
        "For each answer below, score it yourself before looking at the judge's score.\n"
        "Enter 1 for correct, 0.5 for partly correct, 0 for wrong. Enter s to skip.\n"
    )

    agreements: list[tuple[str, float, float]] = []

    for index, record in enumerate(sample, start=1):
        entry = entries[record["id"]]
        print("=" * 78)
        print(f"[{index}/{len(sample)}] {record['id']}  category: {entry.category.value}")
        print(f"\nQuestion:\n  {entry.question}")
        print(f"\nKnown correct answer:\n  {entry.expected_answer or '(none recorded)'}")
        print(f"\nAnswer the system gave:\n  {record['answer'][:1200]}")
        print()

        raw = input("Your score (1 / 0.5 / 0 / s to skip): ").strip().lower()
        if raw == "s":
            continue
        if raw not in SCORE_WORDS:
            print("  not a score, skipping")
            continue

        mine = SCORE_WORDS[raw]
        theirs = float(record["correct"])
        agreements.append((record["id"], mine, theirs))
        verdict = "agree" if abs(mine - theirs) < 0.01 else "DISAGREE"
        print(f"  judge scored {theirs}, you scored {mine} -> {verdict}\n")

    if not agreements:
        print("nothing scored, so nothing to report")
        return 0

    agreed = sum(1 for _, mine, theirs in agreements if abs(mine - theirs) < 0.01)
    rate = agreed / len(agreements)

    print("=" * 78)
    print(f"agreed on {agreed} of {len(agreements)} ({rate:.0%})")

    for question_id, mine, theirs in agreements:
        if abs(mine - theirs) >= 0.01:
            print(f"  disagreed on {question_id}: you {mine}, judge {theirs}")

    if rate < 0.8:
        print(
            "\nThe judge disagrees with you too often for its numbers to be trusted.\n"
            "Improve the judge prompt in eval/judge.py, or use a different judge model,\n"
            "and repeat this check before relying on any measurement."
        )

    if args.output:
        record_path = Path(args.output)
        record_path.write_text(
            json.dumps(
                {
                    "results_file": args.results,
                    "agreement_rate": rate,
                    "scores": [
                        {"id": qid, "mine": mine, "judge": theirs}
                        for qid, mine, theirs in agreements
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nwrote {record_path}")

    return 0 if rate >= 0.8 else 1


if __name__ == "__main__":
    sys.exit(main())
