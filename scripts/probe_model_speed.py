"""Which model can this machine finish the night with?

    python -m scripts.probe_model_speed --write logs/model.txt

The configured model is what the server runs. A smaller machine may not be able to
finish an evaluation run with it: on an 8GB laptop gemma3:12b took over ten minutes
for one answer, which is nine hours for fifty-five questions, and a queue of six runs
would not finish in a week.

So the choice is made by measurement rather than by assumption. Each candidate is
given a realistic prompt — a full set of retrieved records, not "hello" — and the
first that answers fast enough to finish the queue wins.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ollama

# Preference order: the configured model first, then progressively smaller.
CANDIDATES = ["gemma3:12b", "gemma3:4b"]

# Three model calls per question (answer, groundedness, correctness) and 55 questions
# in a run. A run should fit comfortably inside an hour, so one call should land
# inside this. Generous rather than tight: being wrong here costs a whole night.
BUDGET_SECONDS = 20.0

# Synthetic records, deliberately. What is being timed is how long the model takes on
# a prompt of realistic shape and length — three records, mixed script, an Arabic
# question — and none of that needs real content.
PROMPT = """You are answering from company task records.

Records:
[task_db:2800] Task: جرد المخزن Status: Completed Created: 2019-05-24 مراجعة وجرد المخزن
[task_db:2806] Task: جرد المخزن Status: Completed Created: 2019-05-28 متابعة الجرد مع فريق التشغيل
[task_db:2811] Task: عمولات المبيعات Status: Completed مراجعة نسب العمولات للربع الحالي

Answer in the same language as the question, citing the records you used.

Question: ايه موضوع جرد المخزن؟

Answer:"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Pick the model this machine can finish with")
    parser.add_argument("--write", help="File to write the chosen model name to")
    parser.add_argument("--budget", type=float, default=BUDGET_SECONDS)
    args = parser.parse_args()

    # A model far too slow for this machine must not hold the probe up: the whole
    # point is to find that out quickly. Loading is allowed generous time, the timed
    # call is not — anything past this is "too slow" regardless of the exact figure.
    load_budget = max(180.0, args.budget * 6)
    client = ollama.Client(
        host=os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
        timeout=load_budget,
    )

    def answer_once(model: str) -> str:
        response = client.generate(
            model=model,
            prompt=PROMPT,
            keep_alive="5m",
            options={"temperature": 0.0, "num_predict": 200, "seed": 42},
        )
        return response["response"].strip()

    chosen = None
    for model in CANDIDATES:
        try:
            # The first call includes loading the model from disk, which is not what
            # we are measuring. The second is the steady-state cost.
            answer_once(model)
            started = time.monotonic()
            answer = answer_once(model)
            elapsed = time.monotonic() - started
        except Exception as exc:
            reason = "too slow to load" if "timeout" in str(exc).lower() else str(exc)[:70]
            print(f"{model:<14} skipped: {reason}")
            continue

        run_estimate = elapsed * 3 * 55 / 60
        verdict = "fast enough" if elapsed <= args.budget else "too slow"
        print(
            f"{model:<14} {elapsed:6.1f}s per answer  "
            f"~{run_estimate:.0f} min per 55-question run  {verdict}"
        )
        print(f"               answered: {' '.join(answer.split())[:70]}")

        if elapsed <= args.budget and chosen is None:
            chosen = model

    if chosen is None:
        chosen = CANDIDATES[-1]
        print(f"\nnothing met the {args.budget:.0f}s budget; falling back to {chosen}")
    else:
        print(f"\nchosen: {chosen}")

    if args.write:
        Path(args.write).parent.mkdir(parents=True, exist_ok=True)
        Path(args.write).write_text(chosen + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
