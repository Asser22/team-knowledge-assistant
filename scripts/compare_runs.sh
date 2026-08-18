#!/usr/bin/env bash
# Pairs every experiment from the night against the baseline.
#
#   bash scripts/compare_runs.sh
#
# Each run in the queue differs from the baseline in exactly one setting, so the
# comparison that means anything is always experiment-against-baseline. Writing them
# out is mechanical and the queue does it at the end of the night; deciding what each
# one means is not: that belongs in docs/08-results-log.md, written by a person.
#
# Everything goes to logs/comparisons.txt as well as the terminal, so the morning has
# one file to read rather than a scrollback to hunt through.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
RESULTS=eval/results
OUT=logs/comparisons.txt

# Label as passed to --label, and what changed against the baseline.
EXPERIMENTS=(
  "reranking-on|re-ranking turned on"
  "rewriting-on|query rewriting turned on"
  "hybrid-off|sparse retrieval turned off"
  "parent-expansion-off|parent expansion turned off"
  "recency-weight|recency weighting at 0.1"
  "full-volume|all 165,838 groups instead of 6,668"
  # Phase 2. Each of these carries the two fixes, so it is compared against the
  # queue-one baseline the same way: the difference includes the fixes, which is the
  # point. fixed-baseline isolates them on their own.
  "fixed-baseline|the counting and router fixes, retrieval unchanged"
  "fixed-model-router-on|the fixes, with the model router forced back on"
  "language-fix|the answer's language decided in code rather than inferred"
  "best-config|the chosen configuration: re-ranking on, rewriting off, both fixes"
  "best-config-dense-only|the chosen configuration without sparse retrieval"
  "best-config-no-parents|the chosen configuration without parent expansion"
  "three-pieces|final_pieces cut from 5 to 3, since no evidence lands below rank 3"
  "full-volume-best|the chosen configuration on all 165,838 groups"
)

# The newest results file for a label. The date prefix is the day the run finished,
# which for a queue that starts in the evening is not the same day for every run.
newest() {
  ls -t "$RESULTS"/*-"$1".json 2>/dev/null | head -1
}

{
  echo "Comparisons for the run of $(date '+%Y-%m-%d %H:%M')"
  echo

  baseline=$(newest mini-baseline)
  if [ -z "$baseline" ]; then
    echo "There is no baseline run, so nothing can be compared against anything."
    echo "Look for step 9 in logs/summary.txt."
    exit 1
  fi
  echo "baseline: $baseline"
  echo

  for entry in "${EXPERIMENTS[@]}"; do
    label=${entry%%|*}
    description=${entry#*|}
    file=$(newest "$label")

    echo "================================================================"
    echo "$description"
    echo "================================================================"
    if [ -z "$file" ]; then
      echo "  no run: this step failed or was skipped. See logs/summary.txt."
      echo
      continue
    fi
    $PY eval/compare.py "$baseline" "$file"
    echo
  done

  # Phase 8 writes its own files and is a comparison between two models rather than
  # against the baseline, so it is reported rather than diffed.
  echo "================================================================"
  echo "Phase 8, the model comparison"
  echo "================================================================"
  models=$(ls -t "$RESULTS"/*-model-*.json 2>/dev/null)
  if [ -z "$models" ]; then
    echo "  no model comparison files. See step 15 in logs/summary.txt."
  else
    echo "$models" | while read -r file; do
      echo "  $file"
    done
    echo
    echo "  The side by side table is in logs/15-model-comparison.log."
  fi
  echo

  echo "Privacy must be 1.00 in every run above. Anything else stops everything."
} 2>&1 | tee "$OUT"

echo
echo "written to $OUT"
