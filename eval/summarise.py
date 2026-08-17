"""Phase 10, the one page results summary.

    python eval/summarise.py --baseline 2026-08-20-baseline.json --final 2026-09-01-final.json

Section 16.1 asks for one page containing every final metric against its target,
the improvement from baseline to final, the model chosen and why, and what each
Phase 5 technique contributed. This builds that page from the recorded results, so
every number in it comes from a measurement rather than from memory.

It also writes the statement of limits, because section 16.1 requires it and 16.2
checks that limits are stated clearly rather than avoided. Those limits are
properties of the design, not of any particular run, so they are the same every
time and are written here rather than left to be remembered.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

RESULTS_DIR = Path(__file__).resolve().parent / "results"
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "docs" / "14-results-summary.md"

TARGETS = [
    ("context_recall", "Context recall, finding the right content", 0.80),
    ("groundedness", "Groundedness, statements supported by sources", 0.90),
    ("answer_correctness", "Answer correctness", 0.80),
    ("counting_accuracy", "Counting question accuracy", 0.85),
    ("privacy_pass_rate", "Privacy tests passed", 1.00),
]

CATEGORY_LABELS = {
    "search_ar": "Search questions in Egyptian dialect",
    "search_en": "Search questions in English",
    "search_mixed": "Search questions mixing both languages",
    "counting": "Counting questions",
    "time": "Time period questions",
    "privacy": "Privacy tests",
    "unanswerable": "Questions the data cannot answer",
}

# Which of recall and groundedness actually mean something per category. Anything
# not listed here gets both, which is the case for the search and time categories.
MEANINGFUL_METRICS = {
    "counting": set(),  # the figure comes from a query; there is nothing to retrieve or ground
    "privacy": set(),  # passing means returning nothing, so recall would be meaningless
    "unanswerable": {"context_recall"},  # what was retrieved matters; there is nothing to ground
}

# The limits section 16.1 requires, stated honestly. These follow from the design,
# so they hold regardless of what any run measured.
LIMITS = """- Exact counting works on task records, which are structured. It does not work on
  chat text. A question like "how many times did someone mention the budget in chat"
  has no exact answer, and the system says so rather than producing a number that
  looks precise but is not.
- Voice recordings are not included. That is phase 2 of the design document.
- Invented answers are made rare and traceable, not impossible. Every statement can
  be checked against the record it cites, and a verification pass removes statements
  the records do not support, but no system of this type can guarantee it will never
  make a mistake.
- Hidden instructions inside company content are contained by the privacy filter
  rather than fully prevented. The worst case is that the model reveals content the
  person asking was already allowed to see.
- The figures in this summary come from our own test set on our own data. They are
  not comparable to published benchmark numbers.
- Speed and capacity for many users at once were not measured. They are deliberately
  out of scope for the proof of concept."""


def load(name: str) -> dict:
    path = Path(name)
    if not path.exists():
        path = RESULTS_DIR / name
    if not path.exists():
        raise SystemExit(f"no such results file: {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def metric_table(final: dict, baseline: dict | None) -> list[str]:
    lines = [
        "| Measure | Target | Result | Met | Baseline | Change |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    for key, label, target in TARGETS:
        value = final["overall"].get(key, 0.0)
        met = "yes" if value >= target else "**no**"

        if baseline:
            before = baseline["overall"].get(key, 0.0)
            delta = value - before
            sign = "+" if delta > 0.0001 else ("-" if delta < -0.0001 else "")
            change = f"{sign}{abs(delta):.2f}" if sign else "no change"
            lines.append(
                f"| {label} | {target:.2f} | {value:.2f} | {met} | {before:.2f} | {change} |"
            )
        else:
            lines.append(f"| {label} | {target:.2f} | {value:.2f} | {met} | — | — |")

    return lines


def category_table(final: dict) -> list[str]:
    by_category = final.get("by_category", {})
    if not by_category:
        return ["(no per category results recorded)"]

    lines = ["| Category | Recall | Grounded | Correct |", "| --- | --- | --- | --- |"]
    for key, label in CATEGORY_LABELS.items():
        category = by_category.get(key)
        if not category:
            continue

        # Recall and groundedness are not measured for every category. A counting
        # question has no evidence pieces to find, and a privacy test passes by
        # returning nothing. Printing 0.00 there would read as a failure, so those
        # cells are marked as not applicable instead.
        applicable = MEANINGFUL_METRICS.get(key, {"context_recall", "groundedness"})
        cells = [
            f"{category[metric]:.2f}" if metric in applicable else "—"
            for metric in ("context_recall", "groundedness")
        ]
        lines.append(
            f"| {label} | {cells[0]} | {cells[1]} | {category['answer_correctness']:.2f} |"
        )

    lines.append("")
    lines.append(
        "A dash means the measure does not apply to that category, not that it scored "
        "zero. Counting questions have no evidence records to find, and a privacy test "
        "passes by returning nothing at all."
    )
    return lines


def technique_table(final: dict) -> list[str]:
    """What each Phase 5 technique contributed.

    Read from the config recorded with the run, which says which techniques were on.
    The per technique numbers come from the results log, because measuring a
    contribution needs the pair of runs with and without it, which this script is
    not given.
    """
    config = final.get("config", {})
    switches = [
        ("hybrid_search", "Keyword search combined with meaning search"),
        ("reranking", "Re-ranking"),
        ("query_rewriting", "Question rewriting"),
        ("parent_expansion", "Surrounding conversation"),
        ("date_filtering", "Date filtering"),
        ("verification_pass", "Groundedness verification pass"),
    ]

    lines = ["| Technique | In the final system | Contribution |", "| --- | --- | --- |"]
    for key, label in switches:
        enabled = "yes" if config.get(key, False) else "no"
        lines.append(f"| {label} | {enabled} | see docs/08-results-log.md |")

    lines.append("")
    lines.append(
        "Each contribution is the change measured when that technique alone was turned "
        "off, recorded in `docs/08-results-log.md`. Copy the figures across once Phase 5 is "
        "complete."
    )
    return lines


def model_section(final: dict) -> list[str]:
    config = final.get("config", {})
    return [
        f"- Language model: **{config.get('generation_model', 'unknown')}**",
        f"- Embedding model: {config.get('embedding_model', 'unknown')}",
        f"- Re-ranking model: {config.get('reranker') or 'none'}",
        f"- Sampling seed: {config.get('seed', 'not recorded')}, so this run can be reproduced",
        "",
        "The language model was chosen by measuring candidates on our own test set under "
        "identical conditions, using `eval/compare_models.py`. Record the reason for the "
        "choice here: which model handled dialect best, and whether a smaller model came "
        "close enough to prefer it for the hardware saving (Phase 8 Step 6).",
    ]


def build(final: dict, baseline: dict | None) -> str:
    overall = final["overall"]
    all_met = all(overall.get(key, 0.0) >= target for key, _, target in TARGETS)
    privacy_met = overall.get("privacy_pass_rate", 0.0) >= 1.0

    verdict = (
        "**All targets met.**"
        if all_met
        else "**Not all targets met.** The table below shows which."
    )
    if not privacy_met:
        verdict = (
            "**PRIVACY FAILURE. The system is not ready, regardless of the other numbers.** "
            "One failure means the filter let something through; find the path that skipped "
            "it before anything else."
        )

    sections: list[str] = [
        "# Results summary",
        "",
        f"Run `{final.get('run_id', 'unknown')}`, {final.get('timestamp', '')[:10]}. "
        f"{len(final.get('per_question', []))} questions.",
        "",
        verdict,
        "",
        "## Every metric against its target",
        "",
        *metric_table(final, baseline),
        "",
        "The privacy target has no tolerance. It is a blocking measure, not a number to optimise.",
        "",
        "## By question category",
        "",
        *category_table(final),
        "",
        "## What was chosen, and why",
        "",
        *model_section(final),
        "",
        "## What each Phase 5 technique contributed",
        "",
        *technique_table(final),
        "",
        "## Limits, stated honestly",
        "",
        LIMITS,
        "",
        "## What comes next",
        "",
        "Voice processing, sizing for the full company, and the three remaining AI systems "
        "that reuse this foundation: the task description helper, the task assignment "
        "helper, and the skills evaluation system.",
        "",
        "## Evidence behind this page",
        "",
        "- `docs/08-results-log.md` — every run from baseline to final, with what changed",
        "- `eval/results/` — the recorded result of each run, including this one",
        "- `docs/10-phase-checklist.md` — every phase gate and its state",
        "",
    ]
    return "\n".join(sections)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Phase 10 one page results summary")
    parser.add_argument("--final", required=True, help="The final results file")
    parser.add_argument("--baseline", help="The baseline results file, for the improvement column")
    parser.add_argument(
        "--output", help="Where to write it, defaults to docs/14-results-summary.md"
    )
    args = parser.parse_args()

    final = load(args.final)
    baseline = load(args.baseline) if args.baseline else None

    if not baseline:
        print(
            "note: no --baseline given, so the improvement column is empty. Section 16.1\n"
            "      asks for the improvement from baseline to final, so pass it.\n"
        )

    output_path = Path(args.output) if args.output else OUTPUT_PATH
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(build(final, baseline), encoding="utf-8")

    print(f"wrote {output_path}")
    print(
        "\nFill in the two places that need a human: the reason for the model choice, and\n"
        "the per technique contributions from the results log. Everything else came from\n"
        "the recorded measurements."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
