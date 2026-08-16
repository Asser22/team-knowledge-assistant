"""Compares two evaluation runs.

    python eval/compare.py baseline.json 2026-08-20-reranking.json

Shows the per metric change and lists which individual questions improved or
regressed. The overall average hides which specific questions moved, which is
what you need when deciding whether to keep a change.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"

METRICS = [
    "context_recall",
    "context_precision",
    "groundedness",
    "answer_correctness",
    "counting_accuracy",
    "privacy_pass_rate",
    "routing_accuracy",
]


def load(path_or_name: str) -> dict:
    path = Path(path_or_name)
    if not path.exists():
        path = RESULTS_DIR / path_or_name
    if not path.exists():
        raise SystemExit(f"no such results file: {path_or_name}")
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare two evaluation runs")
    parser.add_argument("before")
    parser.add_argument("after")
    args = parser.parse_args()

    before = load(args.before)
    after = load(args.after)

    print(f"before: {before['change_description']} ({before['timestamp'][:10]})")
    print(f"after:  {after['change_description']} ({after['timestamp'][:10]})\n")

    print("measure                 before    after   change")
    for metric in METRICS:
        old = before["overall"].get(metric)
        new = after["overall"].get(metric)
        # A metric neither run could measure is reported as such. Substituting zero
        # would show a change of 0.00 between two runs that measured nothing, which
        # reads as "no difference" rather than "no data".
        if old is None or new is None:
            shown_old = "  -  " if old is None else f"{old:>5.2f}"
            shown_new = "  -  " if new is None else f"{new:>5.2f}"
            print(f"{metric:<22} {shown_old:>6}   {shown_new:>6}    not measured")
            continue
        delta = new - old
        arrow = "+" if delta > 0.0001 else ("-" if delta < -0.0001 else " ")
        print(f"{metric:<22} {old:>6.2f}   {new:>6.2f}   {arrow}{abs(delta):.2f}")

    _print_category_changes(before, after)
    _print_question_changes(before, after)
    return 0


def _print_category_changes(before: dict, after: dict) -> None:
    categories = sorted(set(before.get("by_category", {})) | set(after.get("by_category", {})))
    if not categories:
        return

    print("\nby category, answer correctness")
    for category in categories:
        old = (before.get("by_category", {}).get(category) or {}).get("answer_correctness", 0.0)
        new = (after.get("by_category", {}).get(category) or {}).get("answer_correctness", 0.0)
        delta = new - old
        arrow = "+" if delta > 0.0001 else ("-" if delta < -0.0001 else " ")
        print(f"{category:<22} {old:>6.2f}   {new:>6.2f}   {arrow}{abs(delta):.2f}")


def _print_question_changes(before: dict, after: dict) -> None:
    old_by_id = {q["id"]: q for q in before.get("per_question", [])}
    new_by_id = {q["id"]: q for q in after.get("per_question", [])}

    improved, regressed = [], []
    for question_id, new in new_by_id.items():
        old = old_by_id.get(question_id)
        if not old:
            continue
        delta = new["correct"] - old["correct"]
        if delta > 0.0001:
            improved.append((question_id, old["correct"], new["correct"]))
        elif delta < -0.0001:
            regressed.append((question_id, old["correct"], new["correct"]))

    print(f"\nimproved: {len(improved)}, regressed: {len(regressed)}")
    for question_id, old_value, new_value in regressed:
        print(f"  regressed {question_id}: {old_value:.2f} -> {new_value:.2f}")
    for question_id, old_value, new_value in improved:
        print(f"  improved  {question_id}: {old_value:.2f} -> {new_value:.2f}")


if __name__ == "__main__":
    sys.exit(main())
