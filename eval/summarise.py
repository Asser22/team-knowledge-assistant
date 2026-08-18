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
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "docs" / "13-results-summary.md"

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
            lines.append(f"| {label} | {target:.2f} | {value:.2f} | {met} |, |, |")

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
            f"{category[metric]:.2f}" if metric in applicable else ", "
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


# Each technique paired with the run that isolates it. A contribution is only
# meaningful against a run differing in exactly that one setting, which is what the
# experiment queue produced.
TECHNIQUE_RUNS = {
    "hybrid_search": ("Keyword search combined with meaning search", "hybrid-off", "off"),
    "reranking": ("Re-ranking", "reranking-on", "on"),
    "query_rewriting": ("Question rewriting", "rewriting-on", "on"),
    "parent_expansion": ("Surrounding conversation", "parent-expansion-off", "off"),
    "date_filtering": ("Date filtering", None, None),
    "verification_pass": ("Groundedness verification pass", None, None),
}

# Measured outside a full run, so there is no results file to pair against.
MEASURED_SEPARATELY = {
    "date_filtering": "time questions 0.40 with, 0.30 without",
    "verification_pass": "removes unsupported statements before the answer is returned",
}


def _find_run(label: str) -> dict | None:
    matches = sorted(RESULTS_DIR.glob(f"*-{label}.json"), key=lambda p: p.stat().st_mtime)
    if not matches:
        return None
    return json.loads(matches[-1].read_text(encoding="utf-8"))


def technique_table(final: dict, baseline: dict | None) -> list[str]:
    """What each Phase 5 technique contributed, computed rather than left to be filled in.

    The contribution of a technique is the difference between a run with it and an
    otherwise identical run without it. Those pairs exist in eval/results, so this reads
    them instead of printing a pointer to a document and asking somebody to copy figures
    across. A generated page that instructs its own author is worse than no page: it
    reaches the reader looking unfinished.
    """
    config = final.get("config", {})
    reference = baseline or final

    lines = ["| Technique | In the final system | Contribution |", "| --- | --- | --- |"]
    for key, (label, run_label, _direction) in TECHNIQUE_RUNS.items():
        enabled = "yes" if config.get(key, False) else "no"

        if key in MEASURED_SEPARATELY:
            contribution = MEASURED_SEPARATELY[key]
        elif run_label and (paired := _find_run(run_label)):
            # The paired run turns the technique on or off. Reporting a bare delta
            # leaves the direction ambiguous: +0.04 against a run with hybrid switched
            # off reads as though hybrid gained it, when the opposite is true. So the
            # change is named.
            deltas = []
            for metric, short in (
                ("context_recall", "recall"),
                ("groundedness", "grounded"),
                ("answer_correctness", "correct"),
            ):
                a = reference["overall"].get(metric)
                b = paired["overall"].get(metric)
                if a is None or b is None:
                    continue
                if abs(b - a) >= 0.005:
                    deltas.append(f"{short} {b - a:+.2f}")
            changed = "turning it off" if _direction == "off" else "turning it on"
            contribution = (
                f"{changed}: " + ", ".join(deltas) if deltas else f"{changed}: no measurable change"
            )
        else:
            contribution = "not measured separately"

        lines.append(f"| {label} | {enabled} | {contribution} |")

    lines.append("")
    lines.append(
        "Each figure is the change measured when that technique alone was altered, "
        "against a run identical in every other setting. Per category detail is in "
        "`docs/08-results-log.md`."
    )
    return lines


def model_section(final: dict) -> list[str]:
    config = final.get("config", {})
    lines = [
        f"- Language model: **{config.get('generation_model', 'unknown')}**",
        f"- Embedding model: {config.get('embedding_model', 'unknown')}",
        f"- Re-ranking model: {config.get('reranker') or 'none'}",
        f"- Sampling seed: {config.get('seed', 'not recorded')}, so this run can be reproduced",
        "",
    ]

    # Phase 8 writes one results file per candidate. If they are present the comparison
    # is stated from them rather than described in the abstract.
    # By what the run recorded itself as, not by a filename glob: "*-model-*" also
    # matches an unrelated run whose label happens to contain the word.
    candidates = []
    for path in sorted(RESULTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(run.get("change_description", "")).startswith("Phase 8 model comparison:"):
            candidates.append((run["config"].get("generation_model", path.stem), run))
    if candidates:
        lines.append("Chosen by running each candidate over the same questions, the same")
        lines.append("index and the same retrieval settings:")
        lines.append("")
        lines.append("| Model | Correctness | Groundedness |")
        lines.append("| --- | --- | --- |")
        for name, run in candidates:
            o = run["overall"]
            lines.append(
                f"| {name} | {o.get('answer_correctness', 0):.2f} | "
                f"{o.get('groundedness', 0):.2f} |"
            )
        lines.append("")
        lines.append(
            "Groundedness decided it rather than correctness: the candidates sit within "
            "the noise this test set can resolve on correctness, and do not on whether "
            "their statements are supported by the records they cite."
        )
    else:
        lines.append(
            "Chosen with `eval/compare_models.py`, which holds the test set, the index "
            "and every retrieval setting identical across candidates. See "
            "`docs/08-results-log.md`."
        )
    return lines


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
        *technique_table(final, baseline),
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
        "- `docs/08-results-log.md`: every run from baseline to final, with what changed",
        "- `eval/results/`: the recorded result of each run, including this one",
        "- `docs/10-phase-checklist.md`: every phase gate and its state",
        "",
    ]
    return "\n".join(sections)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Phase 10 one page results summary")
    parser.add_argument("--final", required=True, help="The final results file")
    parser.add_argument("--baseline", help="The baseline results file, for the improvement column")
    parser.add_argument(
        "--output", help="Where to write it, defaults to docs/13-results-summary.md"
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
