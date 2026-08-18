#!/usr/bin/env bash
# The third and last queue: confirm the chosen configuration, then try to break it.
#
#   bash scripts/phase3.sh
#
# Queues one and two chose a configuration by measuring on one test set of 55
# questions. That is exactly the procedure that produces a system tuned to its own
# test set, so this queue does two different things:
#
#   1. Confirms the chosen configuration on the full corpus, with every fix applied.
#      The earlier full-volume run predates the last counting fix, so its counting
#      figure understates what the system now does.
#
#   2. Runs a test set the system has never been evaluated against — different
#      questions, different identities, different years of the corpus. If the numbers
#      hold there, the configuration generalises. If they collapse, it was fitted to
#      the first 55 questions and every decision above needs revisiting. That is the
#      only honest way to answer "is this overfitted", and it cannot be answered by
#      any amount of measurement on the set used to tune.
#
# Then the three things that had never been run at all, because they need a machine
# rather than a metric: the integration tests, the demonstration, and the API against
# real data.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
LOGS=logs
SUMMARY="$LOGS/summary.txt"
DB=data/taskedin.db
FULL=taskedin_full
TODAY=2026-08-16
MODEL=$(cat "$LOGS/model.txt" 2>/dev/null || echo gemma3:12b)
PROGRESS="$LOGS/last-completed-step-3.txt"
DONE_MARKER="$LOGS/phase3-finished.txt"

mkdir -p "$LOGS"
FROM=1
[ "${1:-}" = "--from" ] && FROM=${2:-1}
[ "${1:-}" = "--resume" ] && FROM=$(( $(cat "$PROGRESS" 2>/dev/null || echo 0) + 1 ))

say() { printf '%s  %s\n' "$(date '+%m-%d %H:%M:%S')" "$1" | tee -a "$SUMMARY"; }

BROKEN=""
is_broken() { case " $BROKEN " in *" $1 "*) return 0 ;; esac; return 1; }

ensure_services() {
  bash scripts/qdrant.sh ensure >>"$LOGS/qdrant-ensure.log" 2>&1
  curl -sf -m 5 http://localhost:11434/api/tags >/dev/null 2>&1 || {
    nohup ollama serve >>"$LOGS/ollama.log" 2>&1 &
    sleep 5
  }
}

step() {
  local number=$1 name=$2; shift 2
  local needs=""
  while [ $# -gt 0 ] && [ "$1" != "--" ]; do needs="$needs ${1#needs:}"; shift; done
  [ "${1:-}" = "--" ] && shift
  if [ "$number" -lt "$FROM" ]; then say "p3 step $number $name — skipped, before --from $FROM"; return 0; fi
  for r in $needs; do
    if is_broken "$r"; then say "p3 step $number $name — SKIPPED, needs $r"; BROKEN="$BROKEN $name"; return 0; fi
  done
  ensure_services
  local log="$LOGS/p3-$(printf '%02d' "$number")-$name.log"
  say "p3 step $number $name — started"
  local started=$SECONDS
  if "$@" >"$log" 2>&1; then
    say "p3 step $number $name — ok ($(( (SECONDS-started)/60 )) min, $log)"
  else
    say "p3 step $number $name — FAILED ($(( (SECONDS-started)/60 )) min, $log)"
    say "        last line: $(tail -1 "$log" 2>/dev/null | cut -c1-120)"
    BROKEN="$BROKEN $name"
  fi
  echo "$number" >"$PROGRESS"
}

say ""
say "=== phase 3 starting, from step $FROM, model $MODEL ==="

# The configuration is now the one in config.yaml, so nothing is overridden here. A
# run that has to be told its own settings is not measuring what would be deployed.
step 2 final-config-full -- $PY -u eval/run_eval.py --label "final-config" \
    --collection "$FULL" --db-url "sqlite:///$DB" \
    --model "$MODEL" --judge-model "$MODEL" --today "$TODAY"

# The generalisation test. Different questions, different identities, later years.
step 3 heldout-recent -- $PY -u eval/run_eval.py --label "heldout-recent" \
    --testset eval/testset-recent.json \
    --collection "$FULL" --db-url "sqlite:///$DB" \
    --model "$MODEL" --judge-model "$MODEL" --today "$TODAY"

# Counting on its own, against the full database, with every fix in place.
step 4 counting-direct -- $PY -m scripts.check_counting

# Never run since the move to this machine.
step 5 integration-tests -- $PY -m pytest -q -m integration

# Never run since its questions changed, and it is what gets shown to people.
step 6 demonstration -- $PY -m scripts.demo_poc --collection "$FULL" --with-answers

step 7 comparisons -- bash scripts/compare_runs.sh
step 8 summary -- bash scripts/build_summary.sh

date '+%Y-%m-%d %H:%M:%S' >"$DONE_MARKER"
say "=== phase 3 finished ==="
[ -n "$BROKEN" ] && say "steps that failed or were skipped:$BROKEN"
