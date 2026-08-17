"""Does the model router earn its cost?

    python -m scripts.check_routing

The rules in src/router/router.py settle the unambiguous questions without a model
call. Everything else is passed to the model. On the laptop the rules alone routed
54 of 55 correctly while the model router took 76 seconds a question and misrouted one
the rules got right, which is the worst of both: slower and less accurate.

That question does not need a full evaluation run to answer. Routing is one decision
per question, decided before retrieval and before generation, so it can be measured on
its own in minutes rather than in the hour an evaluation costs — which is habit one in
docs/local/mac-mini-handoff.md, measure the layer rather than the pipeline.

Both settings are run over the same 55 questions and the disagreements are printed,
because the count alone does not say whether the model fixed the hard cases or broke
the easy ones.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.run_eval import expected_route_for, load_testset
from src.router import router


def measure(entries, use_model: bool) -> tuple[int, float, list[tuple[str, str, str, str]]]:
    """Route every question and return how many were right, how long it took, and
    every disagreement as (id, question, expected, actual)."""
    correct = 0
    wrong: list[tuple[str, str, str, str]] = []
    started = time.monotonic()

    for entry in entries:
        expected = expected_route_for(entry)
        actual = router.route(entry.question, use_model=use_model)
        # "both" reaches the path the question needed alongside another, which costs
        # time rather than correctness. run_eval scores it the same way.
        if actual in (expected, "both"):
            correct += 1
        else:
            wrong.append((entry.id, entry.question, expected, actual))

    return correct, time.monotonic() - started, wrong


def report(label: str, total: int, correct: int, seconds: float, wrong: list) -> None:
    print(f"\n{label}")
    print(f"  {correct}/{total} routed correctly ({correct / total:.2f})")
    print(f"  {seconds:.1f}s for {total} questions, {seconds / total:.2f}s each")
    for question_id, question, expected, actual in wrong:
        print(f"    {question_id}: wanted {expected}, got {actual} — {question[:60]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Is the model router worth its cost?")
    parser.add_argument("--testset", help="Path to the test set, defaults to eval/testset.json")
    args = parser.parse_args()

    entries = load_testset(Path(args.testset) if args.testset else None)
    total = len(entries)

    rules_correct, rules_seconds, rules_wrong = measure(entries, use_model=False)
    report("rules only", total, rules_correct, rules_seconds, rules_wrong)

    model_correct, model_seconds, model_wrong = measure(entries, use_model=True)
    report("rules then the model", total, model_correct, model_seconds, model_wrong)

    cost = model_seconds - rules_seconds
    print(f"\nthe model router costs {cost:.0f}s over {total} questions, {cost / total:.1f}s each")
    print(f"and changes accuracy by {(model_correct - rules_correct) / total:+.2f}")

    if model_correct > rules_correct:
        print("\nIt is worth keeping: it routes more questions correctly than the rules alone.")
    elif model_correct == rules_correct:
        print(
            "\nIt is pure cost on this test set: identical accuracy, and every second of\n"
            "the difference above is spent for nothing. Phase 6 Step 2 says turn it off."
        )
    else:
        print(
            "\nIt is worse than the rules alone, not merely more expensive. Turn it off,\n"
            "and read the disagreements above before writing this down: a model that\n"
            "breaks questions the rules got right is a finding, not a tuning problem."
        )

    # Not a gate. It measures a design decision and reports it; nothing in the queue
    # should be skipped because of how it came out.
    return 0


if __name__ == "__main__":
    sys.exit(main())
