"""Is the re-ranker actually ranking, or has it run out of memory?

    python -m scripts.check_reranker

On an 8GB machine the re-ranker returned silently wrong scores under memory
pressure: no exception, a Metal out-of-memory message on stderr, and numbers that
looked ordinary but ranked English filler above an exact Arabic match. Every
re-ranking measurement taken there is void because of it.

This is the check to run before trusting any re-ranked result on new hardware. It
scores five passages against one Arabic query, twice, and fails if the ordering is
wrong or if the two runs disagree.

Run it twice, as docs/local/mac-mini-handoff.md section 1 says: once with nothing else
loaded, and once with the language model resident.

    python -m scripts.check_reranker
    python -m scripts.check_reranker --with-model gemma3:12b

The second is the one that matters. An evaluation run holds the language model, the
embedding model and the re-ranker at the same time, so a re-ranker that passes on an
idle machine and fails under that load would produce a whole night of plausible,
wrong re-ranking results — which is exactly what happened on the laptop.

Exit code 0 means the re-ranker can be trusted on this machine, under the load it
was tested with.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.search import embedder

# Synthetic throughout. The check is about whether the re-ranker orders passages at
# all, which does not need real records, and this file is committed.
QUERY = "جرد المخزن"

# Ordered as they should come out. The first two are about the query, the last three
# are not, and the English sentence is there because a broken re-ranker has ranked it
# above an exact Arabic match.
RELEVANT = [
    "Task: جرد المخزن Status: Completed مراجعة وجرد المخزن",
    "متابعة جرد المخزن مع فريق التشغيل",
]
IRRELEVANT = [
    "[2019-09-04 14:46] 4377: [state changed to Rejected] ended",
    "Task: فيديو تعريفي للمنتج Status: Completed",
    "The quick brown fox jumps over the lazy dog",
]


def load_model_into_memory(model: str) -> None:
    """Make the language model resident, so the re-ranker is measured under the load
    an evaluation run actually applies rather than on an idle machine."""
    import os

    import ollama

    client = ollama.Client(
        host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"), timeout=600
    )
    print(f"loading {model} and holding it in memory")
    client.generate(
        model=model,
        prompt="Reply with one word: ready",
        keep_alive="20m",
        options={"temperature": 0.0, "num_predict": 8, "seed": 42},
    )

    resident = [m.model for m in client.ps().models]
    if not any(m == model or m.startswith(model.split(":")[0]) for m in resident):
        print(f"warning: {model} is not resident after loading; ollama reports {resident}")
    else:
        print(f"resident: {', '.join(resident)}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Is the re-ranker ranking, or out of memory?")
    parser.add_argument(
        "--with-model",
        metavar="MODEL",
        help="Hold this language model in memory while checking, which is the "
        "condition an evaluation run actually creates",
    )
    args = parser.parse_args()

    if args.with_model:
        load_model_into_memory(args.with_model)

    passages = RELEVANT + IRRELEVANT

    runs = []
    for attempt in (1, 2):
        scores = embedder.rerank(QUERY, passages)
        runs.append(tuple(round(s, 6) for s in scores))
        print(f"run {attempt}")
        for score, passage in sorted(zip(scores, passages, strict=True), reverse=True):
            print(f"  {score:+.4f}  {passage[:58]}")

    problems = []

    if runs[0] != runs[1]:
        problems.append("the two runs disagree, so the scores are not reproducible")

    scores = dict(zip(passages, runs[0], strict=True))
    worst_relevant = min(scores[p] for p in RELEVANT)
    best_irrelevant = max(scores[p] for p in IRRELEVANT)

    if worst_relevant <= best_irrelevant:
        problems.append(
            f"an irrelevant passage scored {best_irrelevant:.4f}, at or above the "
            f"weakest relevant one at {worst_relevant:.4f}"
        )

    # A working re-ranker separates these clearly. Scores bunched together are the
    # signature of a computation that was abandoned rather than one that was hard.
    if worst_relevant - best_irrelevant < 0.05:
        problems.append("relevant and irrelevant passages are barely separated")

    condition = f" with {args.with_model} resident" if args.with_model else " on an idle machine"

    if problems:
        print(f"\nRE-RANKER CHECK FAILED{condition}:")
        for problem in problems:
            print(f"  - {problem}")
        print(
            "\nDo not run the re-ranking experiments. Free memory and try again; if it "
            "still fails, this machine cannot measure re-ranking either."
        )
        return 1

    print(
        f"\nok{condition}: relevant {worst_relevant:.4f} clearly above irrelevant "
        f"{best_irrelevant:.4f}, and repeatable. Re-ranking can be trusted here."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
