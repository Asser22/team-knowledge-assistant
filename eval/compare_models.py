"""Phase 8, model comparison.

    python eval/compare_models.py --models gemma3:12b fanar-1-9b --today 2026-08-12

Runs the same test set through each candidate model and reports the numbers side by
side, per language category, which is what Phase 8 Step 3 asks for.

"Only the model changes" is the whole point of this phase, so the script enforces
it rather than trusting the operator: retrieval settings, prompts, chunking, the
test set, and the date are all held fixed, and only models.generation is swapped.
Comparing models before the search is working measures the wrong thing, so run this
after Phase 5, not before.

The judge model is deliberately NOT swapped between candidates. A judge that changes
with the candidate is not a common yardstick, and each model would in effect be
marking its own work. It can be named with --judge-model, which sets it once for the
whole comparison: on a machine that cannot finish with the configured judge, the
choice is between one yardstick that is smaller and no comparison at all.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval import run_eval
from src import config
from src.generate import llm

# Reported per model. Phase 8 Step 3 wants overall correctness and groundedness,
# plus correctness on Arabic and on mixed language questions specifically.
CATEGORY_COLUMNS = [
    ("search_ar", "Arabic"),
    ("search_mixed", "mixed"),
    ("search_en", "English"),
]


def _snapshot_with_swapped_models(
    model: str, sql_model: str | None, judge_model: str | None
) -> dict:
    """The config as this run actually used it.

    load_config returns the file as written, which still names the configured model.
    Recording that would make the snapshot say a run used a model it did not, and the
    snapshot exists so a run can be reproduced.
    """
    snapshot = json.loads(json.dumps(config.load_config()))  # a copy, not the cached dict
    snapshot["models"]["generation"] = model
    if sql_model:
        snapshot["models"]["sql_generation"] = sql_model
    if judge_model:
        snapshot["models"]["judge"] = judge_model
    return snapshot


def run_for_model(model: str, args) -> dict:
    """Evaluate one model with everything else held fixed."""
    print(f"\n{'=' * 78}\nevaluating {model}\n{'=' * 78}")

    entries = run_eval.load_testset(Path(args.testset) if args.testset else None)
    today = date.fromisoformat(args.today) if args.today else None

    engine = None
    if args.db_url:
        from sqlalchemy import create_engine

        engine = create_engine(args.db_url)

    qdrant = run_eval.collection.get_client()

    # Swap only the generation model. The judge stays as configured, so every
    # candidate is marked by the same yardstick.
    real_get = config.get

    def fixed_get(*keys, default=None):
        if keys == ("models", "generation"):
            return model
        if keys == ("models", "sql_generation") and args.sql_model:
            return args.sql_model
        if keys == ("models", "judge") and args.judge_model:
            return args.judge_model
        return real_get(*keys, default=default)

    config.get = fixed_get  # type: ignore[assignment]

    try:
        per_question = []
        scored = []
        by_category: dict[str, list] = {}

        for index, entry in enumerate(entries, start=1):
            print(f"  [{index}/{len(entries)}] {entry.id} {entry.question[:55]}")
            record, scores = run_eval.evaluate_entry(entry, qdrant, engine, today, args.collection)
            per_question.append(record)
            scored.append((entry, scores))
            by_category.setdefault(run_eval.category_key(entry), []).append((entry, scores))

        result = run_eval.EvaluationResult(
            run_id=model.replace(":", "-"),
            change_description=f"Phase 8 model comparison: {model}",
            config=run_eval.current_run_config(),
            config_snapshot=_snapshot_with_swapped_models(model, args.sql_model, args.judge_model),
            overall=run_eval.aggregate(scored),
            by_category={k: run_eval.aggregate(v) for k, v in by_category.items()},
            per_question=per_question,
        )
    finally:
        config.get = real_get  # type: ignore[assignment]

    path = run_eval.results_path(model, prefix="model-")
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    print(f"  wrote {path}")

    return json.loads(result.model_dump_json())


def print_comparison(results: dict[str, dict]) -> None:
    print(
        f"\n{'=' * 78}\nPhase 8 comparison, identical test set and identical retrieval\n{'=' * 78}"
    )

    header = f"{'model':<22}{'correct':>9}{'grounded':>10}{'recall':>8}"
    for _, label in CATEGORY_COLUMNS:
        header += f"{label:>10}"
    print(header)

    for model, result in results.items():
        overall = result["overall"]
        row = (
            f"{model:<22}"
            f"{overall['answer_correctness']:>9.2f}"
            f"{overall['groundedness']:>10.2f}"
            f"{overall['context_recall']:>8.2f}"
        )
        for key, _ in CATEGORY_COLUMNS:
            category = result.get("by_category", {}).get(key)
            row += f"{category['answer_correctness']:>10.2f}" if category else f"{'-':>10}"
        print(row)

    print(
        "\nRecall should be near identical across models. Retrieval does not depend on\n"
        "the generation model, so a large difference means something else changed and\n"
        "the comparison is not valid."
    )

    _print_guidance(results)


def _print_guidance(results: dict[str, dict]) -> None:
    targets = {"answer_correctness": 0.80, "groundedness": 0.90}
    meeting = [
        model
        for model, result in results.items()
        if all(result["overall"][metric] >= target for metric, target in targets.items())
    ]

    print("\nmodels meeting the correctness and groundedness targets:", meeting or "none")
    if len(meeting) > 1:
        print(
            "More than one qualifies. Phase 8 Step 6 says choose the smallest, since it\n"
            "needs less hardware. Check the sizes in Appendix A.3 of the design document."
        )

    print(
        "\nBefore deciding, do Phase 8 Step 4: read the same ten answers from each model.\n"
        "Note which handles dialect naturally, which produces stilted Arabic, and which\n"
        "follows the citation instruction. Metrics do not capture any of that.\n"
        "  python eval/check_judge.py --results eval/results/<file>.json\n"
        "\nAnd Phase 8 Step 5: if the model best at Arabic writes weaker SQL, use a\n"
        "different model for query generation. Pass --sql-model to test that."
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare language models under identical conditions"
    )
    parser.add_argument(
        "--models",
        nargs="+",
        required=True,
        help="Ollama model names, for example gemma3:12b fanar-1-9b",
    )
    parser.add_argument("--sql-model", help="Use a different model for query generation")
    parser.add_argument(
        "--judge-model",
        help="Judge every candidate with this model instead of the configured one. "
        "The same judge for all of them, which is what makes the comparison a "
        "comparison; this only changes which one",
    )
    parser.add_argument("--testset", help="Path to the test set, defaults to eval/testset.json")
    parser.add_argument("--collection", help="Qdrant collection to search")
    parser.add_argument(
        "--today", help="Fix today's date so date questions are identical across models"
    )
    parser.add_argument("--db-url", help="Database URL for the counting path")
    args = parser.parse_args()

    if len(args.models) < 2:
        raise SystemExit("Phase 8 requires at least two models compared under identical conditions")

    available = llm.available_models()
    missing = [m for m in args.models if m not in available]
    if missing:
        raise SystemExit(
            f"these models are not available locally: {', '.join(missing)}\n"
            f"available: {', '.join(available) or 'none'}\n"
            f"pull them first, for example: ollama pull {missing[0]}"
        )

    if not args.today:
        print(
            "warning: no --today given. Date questions resolve against the real date, so a\n"
            "         comparison run across midnight would not be identical. Prefer --today.\n"
        )

    results = {model: run_for_model(model, args) for model in args.models}
    print_comparison(results)

    print(
        "\nRecord the decision and the numbers behind it in docs/08-results-log.md. "
        "Phase 8\nis not complete until the choice is written down with its reasons."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
