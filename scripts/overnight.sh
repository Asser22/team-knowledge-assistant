#!/usr/bin/env bash
# The unattended experiment queue. Each step logs to logs/NN-name.log and appends a
# line to logs/summary.txt, so a night that ran unattended is read from one file.
#
#   bash scripts/overnight.sh            # everything, in order
#   bash scripts/overnight.sh --from 9   # resume at step 9
#
# Deliberately not "set -e": one failed step must not discard the rest of the night.
# Every step logs to logs/NN-name.log and appends a line to logs/summary.txt, so the
# morning starts by reading one file.
#
# What a failed step does discard is the steps that depend on it. Six evaluation runs
# against an index that was never built are six hours spent measuring zero, so a step
# declares what it needs and is skipped if that thing failed. The reason is written to
# the summary, so a skipped step is never mistaken for one that was not reached.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
LOGS=logs
SUMMARY="$LOGS/summary.txt"
DB=data/taskedin.db
WORKING=taskedin_work        # the 6,668 group slice the experiments run on
FULL=taskedin_full           # everything, built last
TODAY=2026-08-16             # fixed so date questions are reproducible

# Phase 8 compares the configured model against an Arabic-first one. Read from a file
# so scripts/check_services.py can verify at step 1 that both are pulled, rather than
# the queue discovering at two in the morning that one is missing.
COMPARISON_MODELS_FILE="$LOGS/comparison-models.txt"

# Where the queue has got to. Written after every step so an interrupted night can
# pick up where it stopped rather than from the beginning, and so something other
# than a person can do the picking up.
PROGRESS="$LOGS/last-completed-step.txt"
DONE_MARKER="$LOGS/queue-finished.txt"

mkdir -p "$LOGS"
FROM=1
case "${1:-}" in
  --from)
    FROM=${2:-1}
    ;;
  --resume)
    # Resume after an interruption that was nobody's decision: a power cut, a
    # shutdown, a crash. The first night this queue ran, the machine was switched off
    # twenty minutes into step 9 and the remaining five hours were spent powered
    # down. Nothing was wrong with the queue and nothing could restart it, because
    # knowing where it had got to needed a person reading a log.
    FROM=$(( $(cat "$PROGRESS" 2>/dev/null || echo 0) + 1 ))
    [ "$FROM" -lt 1 ] && FROM=1
    ;;
esac

# --resume from a queue that already finished must do nothing. Otherwise a boot
# trigger would start the whole night again every time the machine restarted.
if [ "${1:-}" = "--resume" ] && [ -f "$DONE_MARKER" ]; then
  echo "the queue already finished at $(cat "$DONE_MARKER"); nothing to resume"
  exit 0
fi

say() { printf '%s  %s\n' "$(date '+%m-%d %H:%M:%S')" "$1" | tee -a "$SUMMARY"; }

# Which steps failed, and which were skipped because something they needed failed.
BROKEN=""
mark_broken() { BROKEN="$BROKEN $1"; }
is_broken() { case " $BROKEN " in *" $1 "*) return 0 ;; esac; return 1; }

# Qdrant is the one service every step below depends on. Checked before each step
# rather than once at the start, because a service that dies at midnight would
# otherwise turn every remaining step into a failure with an unrelated-looking error.
ensure_services() {
  bash scripts/qdrant.sh ensure >>"$LOGS/qdrant-ensure.log" 2>&1
  curl -sf -m 5 http://localhost:11434/api/tags >/dev/null 2>&1 || {
    nohup ollama serve >>"$LOGS/ollama.log" 2>&1 &
    sleep 5
  }
}

# Runs one step, times it, never aborts the queue.
#   step <number> <name> [needs:<name> ...] -- <command>
step() {
  local number=$1 name=$2; shift 2

  local needs=""
  while [ $# -gt 0 ] && [ "$1" != "--" ]; do
    needs="$needs ${1#needs:}"
    shift
  done
  [ "${1:-}" = "--" ] && shift

  if [ "$number" -lt "$FROM" ]; then
    say "step $number $name, skipped, before --from $FROM"
    return 0
  fi

  local requirement
  for requirement in $needs; do
    if is_broken "$requirement"; then
      say "step $number $name, SKIPPED, it needs $requirement and that failed"
      mark_broken "$name"
      return 0
    fi
  done

  ensure_services

  local log="$LOGS/$(printf '%02d' "$number")-$name.log"
  say "step $number $name, started"
  local started=$SECONDS
  if "$@" >"$log" 2>&1; then
    say "step $number $name, ok ($(( (SECONDS-started)/60 )) min, $log)"
  else
    say "step $number $name, FAILED ($(( (SECONDS-started)/60 )) min, $log)"
    say "        last line: $(tail -1 "$log" 2>/dev/null | cut -c1-120)"
    mark_broken "$name"
  fi

  # Recorded whether it passed or failed: both mean the step is finished with, and
  # --resume should carry on past it rather than repeat an hour that already ran.
  echo "$number" >"$PROGRESS"
}

# One evaluation run. Extra --set arguments are passed through.
evaluate() {
  local label=$1; shift
  $PY -u eval/run_eval.py --label "$label" \
      --collection "$WORKING" --db-url "sqlite:///$DB" \
      --model "$MODEL" --judge-model "$MODEL" --today "$TODAY" "$@"
}

say ""
say "=== overnight queue starting, from step $FROM ==="
say "machine: $(sysctl -n hw.model), $(( $(sysctl -n hw.memsize) / 1073741824 ))GB"

# ---------------------------------------------------------------- gates
# These decide what the rest of the night is worth. They are quick.

step 1 preflight -- $PY -m scripts.check_services
step 2 tests-unit -- $PY -m pytest -q -m "not integration"
step 3 reranker-sanity -- $PY -m scripts.check_reranker

# Which model the night runs on. gemma3:12b if it answers fast enough to finish the
# queue, otherwise gemma3:4b. Written to logs/model.txt by the probe.
step 4 model-probe -- $PY -m scripts.probe_model_speed --write "$LOGS/model.txt"
MODEL=$(cat "$LOGS/model.txt" 2>/dev/null || echo gemma3:4b)
say "model for this run: $MODEL"

# The gate that the laptop taught us to add, and that measuring on an idle machine
# does not answer. An evaluation run holds the language model, BGE-M3 and the
# re-ranker at once; the re-ranker's silent failure is caused by exactly that
# pressure. Step 3 says the re-ranker works when nothing else is loaded. This says
# whether it still works when the night's real load is applied.
step 5 reranker-under-load needs:reranker-sanity needs:model-probe -- \
    $PY -m scripts.check_reranker --with-model "$MODEL"

# If the re-ranker cannot survive the 12B model, it may well survive the 4B one, and
# a measured re-ranking result on the smaller model is worth more than none at all.
if is_broken reranker-under-load && [ "$MODEL" = "gemma3:12b" ] && [ "$FROM" -le 5 ]; then
  say "re-ranking failed under gemma3:12b; retrying the check under gemma3:4b"
  if $PY -m scripts.check_reranker --with-model gemma3:4b \
        >"$LOGS/05-reranker-under-load-4b.log" 2>&1; then
    MODEL=gemma3:4b
    echo "$MODEL" >"$LOGS/model.txt"
    BROKEN=$(echo "$BROKEN" | sed 's/reranker-under-load//')
    say "the re-ranker is sound under gemma3:4b. The night runs on gemma3:4b so that"
    say "step 10 can be measured at all. Every result carries that caveat."
  else
    say "the re-ranker fails under load on this machine whatever the model."
    say "Step 10 will be skipped rather than producing numbers that cannot be trusted."
  fi
fi

# ---------------------------------------------------------------- the index
# The experiments run on the 6,668 group slice, because every number recorded so far
# was measured on it and a comparison against a different corpus is not a comparison.
# The full index is built at the end, when nothing is waiting on it.

step 6 ingest-working -- $PY -m src.ingest.run --taskedin-db "$DB" \
    --limit 6700 --collection "$WORKING" --full-rebuild --progress
step 7 check-index needs:ingest-working -- $PY -m scripts.check_index --collection "$WORKING"

# Priority 7 in the handoff, and the one experiment there that does not need an
# evaluation run to answer. Routing is one decision per question, taken before
# retrieval and before generation, so both settings can be measured over all 55
# questions in minutes instead of spending two of the night's hour-long slots on it.
# It measures and reports; it changes nothing, so the runs below stay comparable with
# every number recorded so far.
step 8 routing-cost -- $PY -m scripts.check_routing

# ---------------------------------------------------------------- the science
# Ordered by what each answers, not by cost. The baseline first, because it is the
# number to present and everything else is measured against it.

step 9  eval-baseline needs:ingest-working -- evaluate "mini-baseline" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false
step 10 eval-reranking needs:ingest-working needs:reranker-under-load -- evaluate "reranking-on" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false
step 11 eval-rewriting needs:ingest-working -- evaluate "rewriting-on" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=true
step 12 eval-hybrid-off needs:ingest-working -- evaluate "hybrid-off" \
    --set retrieval.use_hybrid=false --set retrieval.use_reranking=false \
    --set retrieval.use_query_rewriting=false
step 13 eval-parents-off needs:ingest-working -- evaluate "parent-expansion-off" \
    --set retrieval.use_parent_expansion=false --set retrieval.use_reranking=false \
    --set retrieval.use_query_rewriting=false
step 14 eval-recency needs:ingest-working -- evaluate "recency-weight" \
    --set retrieval.recency_weight=0.1 --set retrieval.use_reranking=false \
    --set retrieval.use_query_rewriting=false

# Phase 8. Two full runs, so it goes after the single-variable experiments.
# The collection and the database are passed explicitly: without them the comparison
# would search the collection named in config.yaml, which is not the one the rest of
# the night measured, and every counting question would score zero for want of a
# database. Two models compared on the wrong corpus is not a model comparison.
#
# The judge and the SQL model are pinned to the night's model rather than left at the
# configured gemma3:12b. They are held identical across both candidates either way, so
# the comparison is unaffected; what it avoids is a night that fell back to gemma3:4b
# for speed spending its last two hours dragging a 12B judge through 110 questions.
step 15 model-comparison needs:ingest-working -- $PY -u eval/compare_models.py \
    --models $(cat "$COMPARISON_MODELS_FILE" 2>/dev/null || echo "gemma3:12b gemma3:4b") \
    --collection "$WORKING" --db-url "sqlite:///$DB" --today "$TODAY" \
    --judge-model "$MODEL" --sql-model "$MODEL"

# ---------------------------------------------------------------- scale
# Last, because it takes hours and nothing above depends on it. Batched and
# resumable: if the night runs out, step 16 can be resumed on its own with --from 16.

step 16 ingest-full -- $PY -m src.ingest.run --taskedin-db "$DB" \
    --collection "$FULL" --full-rebuild --progress
step 17 eval-full-volume needs:ingest-full -- $PY -u eval/run_eval.py --label "full-volume" \
    --collection "$FULL" --db-url "sqlite:///$DB" \
    --model "$MODEL" --judge-model "$MODEL" --today "$TODAY" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false

# ---------------------------------------------------------------- the morning's work
# Mechanical: pairing each experiment against the baseline and building the Phase 10
# page. Doing it here rather than by hand costs minutes at the end of a night that has
# already run for hours, and means the morning starts with the comparisons already
# made. It decides nothing, reading them and writing down what they mean is still
# still work for a person: reading them and writing down what they mean.

step 18 comparisons needs:eval-baseline -- bash scripts/compare_runs.sh
step 19 summary needs:eval-baseline -- bash scripts/build_summary.sh

date '+%Y-%m-%d %H:%M:%S' >"$DONE_MARKER"
say "=== queue finished ==="
[ -n "$BROKEN" ] && say "steps that failed or were skipped:$BROKEN"
say "read $SUMMARY first, then logs/comparisons.txt, then docs/13-results-summary.md"
say "the judge check still needs a person: eval/check_judge.py"
