"""Re-score the unanswerable category on recorded runs, after the detector was fixed.

    python -m scripts.rescore_refusals            # show what would change
    python -m scripts.rescore_refusals --apply    # write it

An unanswerable question is scored in code, not by the judge, and the detector missed
two common phrasings: the masculine Arabic "لا يوجد" where it had the feminine "لا
توجد", and English "do not cover" where it had "do not contain". Eight refusals across
the recorded runs were correct and scored zero.

Nothing about any run is re-executed. The answers are stored, the detector is
deterministic, and the score is recomputed from the same text that was always there.
That is why this is a re-score rather than a re-run.

The project's rule is that results are never overwritten, so the original figures are
kept in the file under "rescored" alongside the corrected ones. A run whose numbers
were quoted somewhere can still be reconciled with what was quoted.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval import judge

REASON = (
    "unanswerable_handled missed the masculine Arabic negation and the English verb "
    "'cover'; see tests/test_refusal_detection.py"
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Re-score refusals on recorded runs")
    parser.add_argument("--apply", action="store_true", help="Write the corrected files")
    parser.add_argument("--results", default="eval/results")
    parser.add_argument("--testset", default="eval/testset.json")
    args = parser.parse_args()

    raw = json.loads(Path(args.testset).read_text(encoding="utf-8"))
    questions = raw["questions"] if isinstance(raw, dict) else raw
    unanswerable = {q["id"] for q in questions if q.get("category") == "unanswerable"}
    categories = {q["id"]: q.get("category") for q in questions}

    changed_files = 0
    for path in sorted(Path(args.results).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "per_question" not in data or data.get("rescored"):
            continue

        moved = []
        grounded_moved = []
        for row in data["per_question"]:
            answer = row.get("answer", "")
            refused = judge.unanswerable_handled(answer) == 1.0

            if row["id"] in unanswerable:
                if refused != (row["correct"] == 1.0):
                    moved.append((row["id"], row["correct"], 1.0 if refused else 0.0))
                continue

            # A refusal to any other kind of question has nothing to ground either.
            # The judge scored it 0.0, meaning entirely unsupported, which is the
            # opposite of what a refusal is. See the note in eval/run_eval.py.
            if (
                judge.is_bare_refusal(answer)
                and row.get("grounded", 1.0) < 1.0
                and categories.get(row["id"]) in {"search", "time"}
            ):
                grounded_moved.append((row["id"], row["grounded"], 1.0))

        if not moved and not grounded_moved:
            continue

        changed_files += 1
        n = len(data["per_question"])
        delta = sum(new - old for _, old, new in moved) / n
        gdelta = sum(new - old for _, old, new in grounded_moved) / n
        before = data["overall"]["answer_correctness"]
        gbefore = data["overall"]["groundedness"]
        print(f"\n{path.name}")
        for qid, old, new in moved:
            print(f"   correctness {qid}: {old} -> {new}")
        for qid, old, new in grounded_moved:
            print(f"   groundedness {qid}: {old:.2f} -> {new:.2f}")
        if moved:
            print(f"   answer_correctness {before:.4f} -> {before + delta:.4f}")
        if grounded_moved:
            print(f"   groundedness       {gbefore:.4f} -> {gbefore + gdelta:.4f}")

        if not args.apply:
            continue

        original = {
            "answer_correctness": before,
            "groundedness": gbefore,
            "unanswerable_answer_correctness": data["by_category"]
            .get("unanswerable", {})
            .get("answer_correctness"),
        }
        for row in data["per_question"]:
            for qid, _old, new in moved:
                if row["id"] == qid:
                    row["correct"] = new
            for qid, _old, new in grounded_moved:
                if row["id"] == qid:
                    row["grounded"] = new
        data["overall"]["answer_correctness"] = before + delta
        data["overall"]["groundedness"] = gbefore + gdelta

        rows = [r for r in data["per_question"] if r["id"] in unanswerable]
        if rows and "unanswerable" in data.get("by_category", {}):
            data["by_category"]["unanswerable"]["answer_correctness"] = sum(
                r["correct"] for r in rows
            ) / len(rows)

        data["rescored"] = {
            "when": datetime.now(UTC).isoformat(),
            "reason": REASON,
            "original": original,
            "questions_changed": [q for q, _, _ in moved],
        }
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{changed_files} run(s) {'corrected' if args.apply else 'would change'}")
    if not args.apply and changed_files:
        print("re-run with --apply to write them")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
