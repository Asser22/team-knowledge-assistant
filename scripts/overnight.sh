#!/usr/bin/env bash
# The overnight queue for the Mac mini. See docs/mac-mini-overnight.md.
#
#   bash scripts/overnight.sh            # everything, in order
#   bash scripts/overnight.sh --from 5   # resume at step 5
#
# Deliberately not "set -e": one failed step must not discard the rest of the night.
# Every step logs to logs/NN-name.log and appends a line to logs/summary.txt, so the
# morning starts by reading one file.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
LOGS=logs
SUMMARY="$LOGS/summary.txt"
DB=data/taskedin.db
WORKING=taskedin_work        # the 6,668 group slice the experiments run on
FULL=taskedin_full           # everything, built last
TODAY=2026-08-16             # fixed so date questions are reproducible

mkdir -p "$LOGS"
FROM=1
[ "${1:-}" = "--from" ] && FROM=${2:-1}

say() { printf '%s  %s\n' "$(date +%H:%M:%S)" "$1" | tee -a "$SUMMARY"; }

# Runs one step, times it, never aborts the queue.
step() {
  local number=$1 name=$2; shift 2
  [ "$number" -lt "$FROM" ] && { say "step $number $name — skipped"; return 0; }
  local log="$LOGS/$(printf '%02d' "$number")-$name.log"
  say "step $number $name — started"
  local started=$SECONDS
  if "$@" >"$log" 2>&1; then
    say "step $number $name — ok ($(( (SECONDS-started)/60 )) min, $log)"
  else
    say "step $number $name — FAILED ($(( (SECONDS-started)/60 )) min, $log)"
  fi
}

# One evaluation run. Extra --set arguments are passed through.
evaluate() {
  local label=$1; shift
  $PY -u eval/run_eval.py --label "$label" \
      --collection "$WORKING" --db-url "sqlite:///$DB" \
      --model "$MODEL" --judge-model "$MODEL" --today "$TODAY" "$@"
}

say "=== overnight queue starting, from step $FROM ==="

# ---------------------------------------------------------------- gates
# These decide what the rest of the night is worth. They are quick.

step 1 preflight $PY -m scripts.check_services
step 2 tests-unit $PY -m pytest -q -m "not integration"
step 3 reranker-sanity $PY -m scripts.check_reranker

# Which model the night runs on. gemma3:12b if it answers fast enough to finish the
# queue, otherwise gemma3:4b. Written to logs/model.txt by the probe.
if [ "$FROM" -le 4 ]; then
  step 4 model-probe $PY -m scripts.probe_model_speed --write "$LOGS/model.txt"
fi
MODEL=$(cat "$LOGS/model.txt" 2>/dev/null || echo gemma3:4b)
say "model for this run: $MODEL"

# ---------------------------------------------------------------- the index
# The experiments run on the 6,668 group slice, because every number recorded so far
# was measured on it and a comparison against a different corpus is not a comparison.
# The full index is built at the end, when nothing is waiting on it.

step 5 ingest-working $PY -m src.ingest.run --taskedin-db "$DB" \
    --limit 6700 --collection "$WORKING" --full-rebuild --progress
step 6 check-index $PY -m scripts.check_index --collection "$WORKING"

# ---------------------------------------------------------------- the science
# Ordered by what each answers, not by cost. The baseline first, because it is the
# number to present and everything else is measured against it.

step 7  eval-baseline    evaluate "mini-baseline" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false
step 8  eval-reranking   evaluate "reranking-on" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false
step 9  eval-rewriting   evaluate "rewriting-on" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=true
step 10 eval-hybrid-off  evaluate "hybrid-off" \
    --set retrieval.use_hybrid=false --set retrieval.use_reranking=false \
    --set retrieval.use_query_rewriting=false
step 11 eval-parents-off evaluate "parent-expansion-off" \
    --set retrieval.use_parent_expansion=false --set retrieval.use_reranking=false \
    --set retrieval.use_query_rewriting=false
step 12 eval-recency     evaluate "recency-weight" \
    --set retrieval.recency_weight=0.1 --set retrieval.use_reranking=false \
    --set retrieval.use_query_rewriting=false

# Phase 8. Two full runs, so it goes after the single-variable experiments.
step 13 model-comparison $PY -u eval/compare_models.py \
    --models gemma3:12b fanar-1-9b --today "$TODAY"

# ---------------------------------------------------------------- scale
# Last, because it takes hours and nothing above depends on it. Batched and
# resumable: if the night runs out, step 14 can be resumed on its own.

step 14 ingest-full $PY -m src.ingest.run --taskedin-db "$DB" \
    --collection "$FULL" --full-rebuild --progress
step 15 eval-full-volume $PY -u eval/run_eval.py --label "full-volume" \
    --collection "$FULL" --db-url "sqlite:///$DB" \
    --model "$MODEL" --judge-model "$MODEL" --today "$TODAY" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false

say "=== queue finished ==="
say "read $SUMMARY first, then eval/results/ and docs/mac-mini-overnight.md section 5"
