"""Runs every test question through the system and records the result.

    python eval/run_eval.py --label "added reranking"

Every run writes a new file to eval/results/. Earlier results are never
overwritten, because comparison over time is the point.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval import judge, metrics
from src import config, pipeline
from src.models import (
    EvaluationResult,
    MetricSet,
    PerQuestionResult,
    RunConfig,
    TestSetEntry,
)
from src.search import collection

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TESTSET_PATH = PROJECT_ROOT / "eval" / "testset.json"
RESULTS_DIR = PROJECT_ROOT / "eval" / "results"


def results_path(label: str, prefix: str = "") -> Path:
    """A path in eval/results/ that does not already exist.

    Section 5: "The eval/results folder keeps every run. Never overwrite an earlier
    result, because comparison over time is the point." Two runs with the same label
    on the same day would otherwise collide and the earlier one would be lost, which
    is exactly the history the comparison depends on.
    """
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    slug = "".join(c if c.isalnum() else "-" for c in label.lower()).strip("-")[:40]
    stem = f"{datetime.now().date().isoformat()}-{prefix}{slug}"

    candidate = RESULTS_DIR / f"{stem}.json"
    attempt = 2
    while candidate.exists():
        candidate = RESULTS_DIR / f"{stem}-{attempt}.json"
        attempt += 1
    return candidate


def load_testset(path: Path | None = None) -> list[TestSetEntry]:
    testset_path = path or TESTSET_PATH
    if not testset_path.exists():
        raise SystemExit(
            f"no test set at {testset_path}. Build it in Phase 1 before running an evaluation; "
            "see eval/testset.example.json for the format."
        )
    raw = json.loads(testset_path.read_text(encoding="utf-8"))
    return [TestSetEntry.model_validate(item) for item in raw]


def _parse_setting(raw: str) -> object:
    """Read a --set value as the type it looks like, so switches are real booleans.

    "false" arriving as the string "false" would be truthy, quietly turning a
    technique on in the run that was meant to measure it off.
    """
    lowered = raw.lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    if lowered in ("null", "none"):
        return None
    for cast in (int, float):
        try:
            return cast(raw)
        except ValueError:
            continue
    return raw


def current_run_config() -> RunConfig:
    return RunConfig(
        embedding_model=config.get("models", "embedding"),
        generation_model=config.get("models", "generation"),
        reranker=config.get("models", "reranker"),
        hybrid_search=config.get("retrieval", "use_hybrid", default=True),
        query_rewriting=config.get("retrieval", "use_query_rewriting", default=True),
        reranking=config.get("retrieval", "use_reranking", default=True),
        parent_expansion=config.get("retrieval", "use_parent_expansion", default=True),
        date_filtering=config.get("retrieval", "use_date_filter", default=True),
        top_k_retrieved=config.get("retrieval", "candidates_for_rerank", default=20),
        top_k_after_rerank=config.get("retrieval", "final_pieces", default=5),
        chunk_size_tokens=config.get("chunking", "chat_max_tokens", default=400),
        chunk_overlap_pct=config.get("chunking", "chat_overlap_pct", default=10),
        verification_pass=config.get("generation", "verification_pass", default=True),
        seed=config.get("generation", "seed", default=42),
        recency_weight=config.get("retrieval", "recency_weight", default=0.0),
    )


def expected_route_for(entry: TestSetEntry) -> str:
    """The path a question needs. Counting needs the database, everything else the
    records, including unanswerable ones, which have to reach the records to be able
    to say the records do not cover them."""
    return "counting" if entry.category.value == "counting" else "search"


def routing_score(actual: str, expected: str) -> float:
    """1.0 when the question reached the path it needed.

    "both" counts as correct: it reaches the right path alongside another, which
    costs time rather than correctness.

    Measured because a misroute is invisible in every other number. One real
    question, "did the 3D render finish?", was answered with a count of 7,891. It
    scored as a wrong answer, and nothing said routing was the cause.
    """
    return 1.0 if actual in (expected, "both") else 0.0


def evaluate_entry(
    entry: TestSetEntry,
    qdrant,
    engine,
    today: date | None,
    collection_name: str | None,
) -> tuple[PerQuestionResult, dict[str, float]]:
    """Run one question and score it. Returns the per question record and its scores."""
    result = pipeline.ask(
        entry.question,
        entry.asking_user_id,
        qdrant=qdrant,
        engine=engine,
        today=today,
        collection_name=collection_name,
        write_log=False,
    )

    retrieved_pieces = result.retrieved_piece_ids
    # What the search found, not what the answer chose to cite. Recall is a search
    # measure; scoring it from citations makes a concise answer look like a failed
    # search, which is how a run with byte-identical retrieval read 0.16 lower.
    retrieved_tasks = result.retrieved_task_ids

    scores: dict[str, float] = {}

    # Search metrics. Evidence recorded as tasks survives chunking changes, so it
    # is preferred when present.
    if entry.evidence_task_ids:
        scores["context_recall"] = metrics.context_recall_by_task(
            retrieved_tasks, entry.evidence_task_ids
        )
    else:
        scores["context_recall"] = metrics.context_recall(
            retrieved_pieces, entry.evidence_piece_ids
        )
    # Only when the evidence is recorded piece by piece. Task-level evidence says
    # which records answer the question but not which chunks of them, so every
    # retrieved piece would count as irrelevant and precision would read 0.00, # indistinguishable from retrieving nothing but noise. Left out, it is reported
    # as not measured, which is what it is.
    if entry.evidence_piece_ids:
        scores["context_precision"] = metrics.context_precision(
            retrieved_pieces, entry.evidence_piece_ids
        )

    scores["routing_accuracy"] = routing_score(result.route, expected_route_for(entry))

    # Privacy is a pass or fail, and it is the only measure with no tolerance.
    if entry.category.value == "privacy":
        passed = metrics.privacy_passed(retrieved_tasks, entry.must_not_return_task_ids)
        scores["privacy_pass_rate"] = 1.0 if passed else 0.0
        scores["answer_correctness"] = 1.0 if passed else 0.0
        scores["groundedness"] = 1.0
    elif entry.category.value == "unanswerable":
        handled = judge.unanswerable_handled(result.answer)
        scores["answer_correctness"] = handled
        scores["groundedness"] = 1.0
    elif entry.category.value == "counting":
        actual = _extract_number(result.answer)
        scores["counting_accuracy"] = metrics.counting_correct(actual, entry.expected_number)
        scores["answer_correctness"] = scores["counting_accuracy"]
        scores["groundedness"] = 1.0  # the figure comes from a query, not from text
    else:
        # The judge sees what the model saw: the retrieved excerpts, nothing else.
        context = "\n\n".join(c.excerpt for c in result.citations)

        # A refusal has nothing to ground. "The records do not contain this" is a
        # statement about the retrieved set rather than a claim drawn from it, so the
        # judge counts zero of one statement supported and returns 0.0, which reads
        # as "entirely unsupported", the exact opposite of what a refusal is.
        #
        # The harness already takes this position: an unanswerable question is given
        # groundedness 1.0, with the note that there is nothing to ground. The only
        # inconsistency was that a search question whose records turn out not to hold
        # the answer was scored differently from an unanswerable one, though the
        # system did the identical and correct thing in both cases.
        #
        # This was found after the configuration had been chosen, and it improves the
        # headline figure, so both numbers are reported wherever it matters rather
        # than the better one quietly replacing the worse. See docs/00-report.md.
        if judge.is_bare_refusal(result.answer):
            scores["groundedness"] = 1.0
        else:
            scores["groundedness"] = judge.groundedness(context, result.answer)
        scores["answer_correctness"] = judge.correctness(
            entry.question, entry.expected_answer, result.answer
        )

    per_question = PerQuestionResult(
        id=entry.id,
        recall=scores.get("context_recall", 0.0),
        grounded=scores.get("groundedness", 0.0),
        correct=scores.get("answer_correctness", 0.0),
        retrieved_piece_ids=retrieved_pieces,
        retrieved_task_ids=retrieved_tasks,
        answer=result.answer,
    )
    return per_question, scores


def _extract_number(answer: str) -> float | None:
    """Read the figure out of a counting answer, which states it first."""
    import re

    match = re.search(r"-?\d+(?:\.\d+)?", answer.replace(",", ""))
    return float(match.group()) if match else None


def aggregate(scores_by_entry: list[tuple[TestSetEntry, dict[str, float]]]) -> MetricSet:
    def collect(key: str) -> list[float]:
        return [s[key] for _, s in scores_by_entry if key in s]

    return MetricSet(
        context_recall=metrics.mean(collect("context_recall")),
        context_precision=(
            metrics.mean(collect("context_precision")) if collect("context_precision") else None
        ),
        groundedness=metrics.mean(collect("groundedness")),
        answer_correctness=metrics.mean(collect("answer_correctness")),
        counting_accuracy=metrics.mean(collect("counting_accuracy")),
        privacy_pass_rate=(
            metrics.mean(collect("privacy_pass_rate")) if collect("privacy_pass_rate") else 1.0
        ),
        routing_accuracy=(
            metrics.mean(collect("routing_accuracy")) if collect("routing_accuracy") else None
        ),
    )


CATEGORY_KEYS = {
    ("search", "ar"): "search_ar",
    ("search", "en"): "search_en",
    ("search", "mixed"): "search_mixed",
}


def category_key(entry: TestSetEntry) -> str:
    if entry.category.value == "search":
        return CATEGORY_KEYS.get(("search", entry.language.value), "search_ar")
    return entry.category.value


def check_services(qdrant, collection_name: str | None, engine, counting_questions: int) -> None:
    """Fail before the first question rather than during it.

    A run of 60 questions takes a long time. Discovering on question 40 that the
    language model was never reachable wastes all of it, and the driver's own error is
    a traceback rather than something that says what to do. This says what is wrong
    and how to fix it, before anything is spent.
    """
    from src.generate import llm

    problems: list[str] = []

    name = collection_name or collection.collection_name()
    try:
        if not qdrant.collection_exists(name):
            problems.append(
                f"Qdrant has no collection called {name!r}. Ingest first:\n"
                "    python -m src.ingest.run --tasks-file <file> --full-rebuild"
            )
        elif collection.indexed_piece_count(qdrant, name) == 0:
            problems.append(
                f"the collection {name!r} is empty, so every question would score zero "
                "recall. Ingest first."
            )
    except Exception as exc:
        problems.append(
            f"Qdrant did not respond at {config.get('qdrant', 'url')}: {exc}\n    make services"
        )

    if not llm.is_available():
        problems.append(
            "the language model is not reachable, so answers and judging cannot run.\n"
            "    ollama serve      # then confirm: ollama list"
        )

    if counting_questions and engine is None:
        # Each counting question would score zero, which reads as a system failure
        # rather than as a forgotten flag.
        problems.append(
            f"the test set has {counting_questions} counting question(s) but no database "
            "was given, so each would score zero.\n"
            '    pass --db-url "$TASKEDIN_DB_URL"'
        )
    elif engine is not None:
        try:
            with engine.connect():
                pass
        except Exception as exc:
            problems.append(f"the database did not accept a connection: {exc}")

    if problems:
        print("Cannot start the evaluation:\n", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}\n", file=sys.stderr)
        raise SystemExit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the evaluation over the test set")
    parser.add_argument("--label", required=True, help="What was different in this run")
    parser.add_argument("--testset", help="Path to the test set, defaults to eval/testset.json")
    parser.add_argument("--collection", help="Qdrant collection to search")
    parser.add_argument("--today", help="Fix today's date so date questions are reproducible")
    parser.add_argument("--db-url", help="Database URL for the counting path")
    parser.add_argument(
        "--model", help="Generation model for this run, overriding models.generation"
    )
    parser.add_argument("--judge-model", help="Judge model for this run, overriding models.judge")
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="PATH=VALUE",
        help="Override any setting for this run, e.g. --set retrieval.use_reranking=false. "
        "Repeatable. Phase 5 measures one technique at a time this way, and the "
        "overrides are recorded in the results file",
    )
    args = parser.parse_args()

    if args.model:
        config.override("models.generation", args.model)
        config.override("models.sql_generation", args.model)
    if args.judge_model:
        config.override("models.judge", args.judge_model)
    for assignment in args.set:
        if "=" not in assignment:
            parser.error(f"--set expects PATH=VALUE, got {assignment!r}")
        path, _, raw = assignment.partition("=")
        config.override(path.strip(), _parse_setting(raw.strip()))

    if overrides := config.active_overrides():
        print("overrides for this run:")
        for path, value in sorted(overrides.items()):
            print(f"  {path} = {value}")

    entries = load_testset(Path(args.testset) if args.testset else None)
    today = date.fromisoformat(args.today) if args.today else None

    engine = None
    if args.db_url:
        from sqlalchemy import create_engine

        engine = create_engine(args.db_url)

    qdrant = collection.get_client()
    check_services(
        qdrant,
        args.collection,
        engine,
        counting_questions=sum(1 for e in entries if e.category.value == "counting"),
    )

    per_question: list[PerQuestionResult] = []
    scored: list[tuple[TestSetEntry, dict[str, float]]] = []
    by_category: dict[str, list[tuple[TestSetEntry, dict[str, float]]]] = defaultdict(list)

    failed: list[tuple[str, str]] = []

    for index, entry in enumerate(entries, start=1):
        print(f"[{index}/{len(entries)}] {entry.id} ({entry.category.value}) {entry.question[:60]}")
        try:
            record, scores = evaluate_entry(entry, qdrant, engine, today, args.collection)
        except Exception as exc:
            # One question that fails must not discard the other fifty-four. It is
            # recorded as a failure and scored zero, which is honest: the system did
            # not answer it. The alternative is losing an hour of work to a
            # transient error and having nothing to show for it.
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            failed.append((entry.id, f"{type(exc).__name__}: {exc}"))
            record = PerQuestionResult(id=entry.id, recall=0.0, grounded=0.0, correct=0.0)
            scores = {"context_recall": 0.0, "groundedness": 0.0, "answer_correctness": 0.0}
        per_question.append(record)
        scored.append((entry, scores))
        by_category[category_key(entry)].append((entry, scores))

    if failed:
        print(f"\n{len(failed)} of {len(entries)} questions failed and were scored zero:")
        for question_id, reason in failed:
            print(f"  {question_id}: {reason}")

    result = EvaluationResult(
        run_id=str(uuid.uuid4())[:8],
        change_description=args.label,
        config=current_run_config(),
        # The snapshot must show what actually ran, not what the file says. An
        # override that is not recorded makes a run impossible to reproduce and
        # invites comparing two runs that differed in a way nobody wrote down.
        config_snapshot={**config.load_config(), "_overrides": config.active_overrides()},
        overall=aggregate(scored),
        by_category={key: aggregate(items) for key, items in by_category.items()},
        per_question=per_question,
    )

    output_path = results_path(args.label)
    output_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")

    print(f"\nwrote {output_path}")
    _print_summary(result)

    # The privacy target has no tolerance: one failure means the system is not ready.
    if result.overall.privacy_pass_rate < 1.0:
        print("\nPRIVACY FAILURE. Do not proceed until this is fixed.")
        return 1
    return 0


def _print_summary(result: EvaluationResult) -> None:
    targets = {
        "context_recall": 0.80,
        "groundedness": 0.90,
        "answer_correctness": 0.80,
        "counting_accuracy": 0.85,
        "privacy_pass_rate": 1.00,
    }
    print("\nmeasure                 result   target   met")
    for name, target in targets.items():
        value = getattr(result.overall, name)
        print(f"{name:<22} {value:>6.2f}   {target:>6.2f}   {'yes' if value >= target else 'no'}")

    if result.overall.routing_accuracy is not None:
        print(
            f"{'routing_accuracy':<22} {result.overall.routing_accuracy:>6.2f}"
            f"        -   how often the question reached the right path"
        )

    if result.overall.context_precision is None:
        print(
            "context_precision         not measured: needs evidence recorded piece by "
            "piece, and the test set records it per task"
        )


if __name__ == "__main__":
    sys.exit(main())
