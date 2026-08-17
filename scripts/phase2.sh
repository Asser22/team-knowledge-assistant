#!/usr/bin/env bash
# The second queue. Runs the moment the first one finishes, so the machine is never
# idle between them.
#
#   bash scripts/phase2.sh              # wait for the first queue, then run
#   bash scripts/phase2.sh --now        # do not wait; the first queue is already done
#   bash scripts/phase2.sh --from 4     # resume at step 4
#
# The first queue (scripts/overnight.sh) measured each retrieval technique on its own
# against a fixed baseline, which is what Phase 5 asks for. It could not do two other
# things, and this queue does both:
#
#   1. Apply the two fixes the measurements found. They were held back deliberately:
#      every run in the first queue differs from its baseline in exactly one setting,
#      and changing the system underneath would have made each remaining result differ
#      in two. That is ground rule 2, and it is the whole reason those results can be
#      compared at all.
#
#   2. Combine what the single-variable results actually said. Measuring five
#      techniques separately tells you what each is worth on its own; it does not tell
#      you what the best configuration is, because the effects are not additive.
#
# Same conventions as the first queue: no `set -e`, one log per step, a line per step
# in logs/summary.txt, and logs/last-completed-step-2.txt so an interruption resumes
# rather than restarts.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
LOGS=logs
SUMMARY="$LOGS/summary.txt"
DB=data/taskedin.db
WORKING=taskedin_work
FULL=taskedin_full
TODAY=2026-08-16          # the same fixed date as queue one, so runs stay comparable

PROGRESS="$LOGS/last-completed-step-2.txt"
DONE_MARKER="$LOGS/phase2-finished.txt"
QUEUE_ONE_DONE="$LOGS/queue-finished.txt"

mkdir -p "$LOGS"

WAIT=1
FROM=1
case "${1:-}" in
  --now) WAIT=0 ;;
  --from) FROM=${2:-1}; WAIT=0 ;;
  --resume) FROM=$(( $(cat "$PROGRESS" 2>/dev/null || echo 0) + 1 )); WAIT=0 ;;
esac

if [ -f "$DONE_MARKER" ]; then
  echo "phase 2 already finished at $(cat "$DONE_MARKER")"
  exit 0
fi

say() { printf '%s  %s\n' "$(date '+%m-%d %H:%M:%S')" "$1" | tee -a "$SUMMARY"; }

# ---------------------------------------------------------------- the handover
# Two queues sharing one GPU must not overlap. An evaluation holds the language model,
# BGE-M3 and the re-ranker at once; a second one alongside it would not merely be slow,
# it would put the re-ranker back under exactly the memory pressure that made it return
# silently wrong scores on the laptop. So this waits for a file the first queue writes
# only when it has finished every step.
if [ "$WAIT" = "1" ]; then
  say ""
  say "=== phase 2 armed, waiting for queue one to finish ==="
  waited=0
  while [ ! -f "$QUEUE_ONE_DONE" ]; do
    sleep 60
    waited=$(( waited + 1 ))
    # A note every half hour, so a tail of the summary shows it is alive rather than
    # stuck. Twelve hours is longer than queue one can plausibly take; past that,
    # something is wrong and a person should look.
    [ $(( waited % 30 )) -eq 0 ] && say "phase 2 still waiting, ${waited} min"
    if [ "$waited" -gt 720 ]; then
      say "phase 2 gave up waiting after 12 hours. Queue one never finished."
      exit 1
    fi
  done
  say "queue one finished. Starting phase 2."
fi

BROKEN=""
mark_broken() { BROKEN="$BROKEN $1"; }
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

  if [ "$number" -lt "$FROM" ]; then
    say "p2 step $number $name — skipped, before --from $FROM"
    return 0
  fi

  local requirement
  for requirement in $needs; do
    if is_broken "$requirement"; then
      say "p2 step $number $name — SKIPPED, it needs $requirement and that failed"
      mark_broken "$name"
      return 0
    fi
  done

  ensure_services
  local log="$LOGS/p2-$(printf '%02d' "$number")-$name.log"
  say "p2 step $number $name — started"
  local started=$SECONDS
  if "$@" >"$log" 2>&1; then
    say "p2 step $number $name — ok ($(( (SECONDS-started)/60 )) min, $log)"
  else
    say "p2 step $number $name — FAILED ($(( (SECONDS-started)/60 )) min, $log)"
    say "        last line: $(tail -1 "$log" 2>/dev/null | cut -c1-120)"
    mark_broken "$name"
  fi
  echo "$number" >"$PROGRESS"
}

MODEL=$(cat "$LOGS/model.txt" 2>/dev/null || echo gemma3:12b)

evaluate() {
  local label=$1; shift
  $PY -u eval/run_eval.py --label "$label" \
      --collection "$WORKING" --db-url "sqlite:///$DB" \
      --model "$MODEL" --judge-model "$MODEL" --today "$TODAY" "$@"
}

say ""
say "=== phase 2 starting, from step $FROM, model $MODEL ==="

# ---------------------------------------------------------------- apply the fixes
# The gate. Nothing below is worth running against a tree whose tests do not pass, and
# a merge conflict must stop the queue rather than be measured.

# The branch holds only the source changes. This queue's own scripts are already on
# main, because they had to exist before it could run.
step 1 merge-fixes -- bash -c '
  git rev-parse --verify code-fixes >/dev/null 2>&1 || { echo "no code-fixes branch to merge"; exit 1; }
  git merge --no-edit code-fixes
'
step 2 tests-after-merge needs:merge-fixes -- $PY -m pytest -q -m "not integration"

# ---------------------------------------------------------------- what the fixes did
# One variable at a time still, so each fix can be attributed. Both runs use the same
# retrieval settings as the queue-one baseline, which is what they are compared against.

# routing.use_model now defaults to false, so this run carries both fixes at once.
# They are separable in the numbers regardless: the counting fix can only move
# counting_accuracy, and the router fix can only move routing_accuracy and the
# categories a misroute lands in.
step 3 eval-fixed needs:tests-after-merge -- evaluate "fixed-baseline" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false

# Isolates the router: the fixes applied, but the model router forced back on. The
# difference against step 3 is the router alone.
step 4 eval-fixed-model-router needs:tests-after-merge -- evaluate "fixed-model-router-on" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false \
    --set routing.use_model=true

# ---------------------------------------------------------------- the best configuration
# Phase 5 measured each technique alone. That says what each is worth on its own; it
# does not say what the best combination is, because the effects are not additive.
# Queue one found, all against the same baseline:
#
#   re-ranking on          recall +0.04, groundedness +0.03, time recall +0.20
#   hybrid off             recall +0.04, groundedness -0.01, correctness -0.02
#                          — English recall +0.12 and time +0.20, which is the same
#                            two categories re-ranking fixed. They may be the same
#                            win found twice, in which case combining gains nothing.
#   parent expansion off   no change in any measure at all
#   query rewriting on     recall -0.02, correctness -0.05
#   recency weight on      correctness -0.02, nothing else
#
# So the candidate is: re-ranking on, hybrid on, rewriting off, recency off, both
# fixes. Step 6 tests whether dropping sparse retrieval on top of re-ranking adds
# anything or whether the two were fixing the same questions.

# ---------------------------------------------------------------- the language fix
# Measured on the two completed runs: 40% of answers came back in a different language
# from the question, and every one was an Arabic question answered in English. Privacy,
# unanswerable and time questions mismatched 100% of the time — whenever the system has
# to explain an absence it reverts to English. The language is now decided by our own
# detector and handed to the model rather than inferred by it.
#
# Merged separately and measured on its own, because it changes what every answer looks
# like and therefore can move correctness and groundedness. Folding it in with the
# counting and router fixes would make step 3 differ from the baseline in three ways.
step 5 merge-language-fix needs:tests-after-merge -- bash -c '
  git rev-parse --verify language-fix >/dev/null 2>&1 || { echo "no language-fix branch"; exit 1; }
  git merge --no-edit language-fix
'
step 6 tests-after-language needs:merge-language-fix -- $PY -m pytest -q -m "not integration"
step 7 eval-language needs:tests-after-language -- evaluate "language-fix" \
    --set retrieval.use_reranking=false --set retrieval.use_query_rewriting=false

# ---------------------------------------------------------------- the best configuration
step 8 eval-best needs:tests-after-language -- evaluate "best-config" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false

step 9 eval-best-dense-only needs:tests-after-language -- evaluate "best-config-dense-only" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false \
    --set retrieval.use_hybrid=false

# ---------------------------------------------------------------- fewer pieces
# context_precision was measured for the first time on 17 August, offline, from the
# piece evidence scripts/resolve_evidence_pieces.py resolves and the retrieved ids
# every results file already stored. It is 0.23 against a **ceiling of 0.24**, because
# retrieval always returns final_pieces of them and only 1.22 are relevant per
# question. So precision is at 95% of what is achievable, and 100% with re-ranking on.
#
# The rank distribution is what makes this actionable. With re-ranking on, every
# evidence piece that is retrieved at all lands at rank 1, 2 or 3 — none at 4 or 5,
# across all 34 questions with piece evidence. Two of the five slots handed to the
# model are therefore noise by construction, and this measures cutting them: it should
# raise the precision ceiling from 0.24 to about 0.39, cost nothing in recall, and may
# help groundedness, since the model is given less irrelevant content to wander into.
step 10 eval-three-pieces needs:tests-after-language -- evaluate "three-pieces" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false \
    --set retrieval.final_pieces=3

# Parent expansion changed nothing measurable, so this asks the only question left
# about it: whether it can be dropped for the compute it costs.
step 11 eval-best-no-parents needs:tests-after-language -- evaluate "best-config-no-parents" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false \
    --set retrieval.use_parent_expansion=false

# ---------------------------------------------------------------- at full volume
# Queue one built taskedin_full and measured it with the queue-one baseline settings.
# This measures the configuration actually chosen, on everything, which is the number
# that describes the system as it would be deployed.

step 12 eval-full-best -- $PY -u eval/run_eval.py --label "full-volume-best" \
    --collection "$FULL" --db-url "sqlite:///$DB" \
    --model "$MODEL" --judge-model "$MODEL" --today "$TODAY" \
    --set retrieval.use_reranking=true --set retrieval.use_query_rewriting=false

# Phase 9 requires privacy re-verified on full data. It is verified in every run
# above, but this one asks the question on its own terms and against the whole corpus,
# because it is the measure with no tolerance.
step 13 privacy-full -- $PY -m pytest -q tests/test_privacy.py tests/test_permission_filter.py

# ---------------------------------------------------------------- the record
step 14 comparisons -- bash scripts/compare_runs.sh
step 15 summary -- bash scripts/build_summary.sh

date '+%Y-%m-%d %H:%M:%S' >"$DONE_MARKER"
say "=== phase 2 finished ==="
[ -n "$BROKEN" ] && say "steps that failed or were skipped:$BROKEN"
say "read $SUMMARY, then logs/comparisons.txt"
say ""
say "STILL NEEDS A PERSON, and it gates two of the five numbers:"
say "  $PY eval/check_judge.py --results eval/results/<the run you will quote>.json"
say "It shows ten answers and asks for your score on each. No queue can do it."
