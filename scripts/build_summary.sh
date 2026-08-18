#!/usr/bin/env bash
# Builds the Phase 10 one page summary from whatever the night actually produced.
#
#   bash scripts/build_summary.sh
#
# eval/summarise.py needs to be told which run is the final one. The queue knows: the
# full volume run if it happened, because that is the system as it would be deployed,
# and the baseline otherwise. Choosing here rather than by hand in the morning means
# the page exists whatever the night managed to finish.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
RESULTS=eval/results

newest() { ls -t "$RESULTS"/*-"$1".json 2>/dev/null | head -1; }

baseline=$(newest mini-baseline)

# The final run is the system as it would be deployed, so it must be the full corpus
# with the configuration actually chosen — not merely the first thing whose label
# starts with "full-volume". That distinction is not cosmetic: the plain full-volume
# run used the pre-fix configuration and missed two targets, so picking it would have
# published the worst full-corpus result as the headline.
#
# Ordered best first; the first one that exists wins. final-config is the run made
# with config.yaml exactly as committed and nothing overridden, which is the only run
# that describes what a deployed instance would actually do.
final=""
for label in three-at-sixty-tuning wider-shortlist-tuning final-config full-volume-best full-volume-three-pieces full-volume; do
  candidate=$(newest "$label")
  if [ -n "$candidate" ]; then
    final=$candidate
    echo "final run: $label"
    break
  fi
done

if [ -z "$baseline" ]; then
  echo "no baseline run, so there is no summary to build"
  exit 1
fi

if [ -z "$final" ]; then
  # Not a failure. The full volume run is the last thing in the queue and the first
  # thing a short night loses; the summary of the 6,668 group results is still the
  # summary of what was measured, and it says so.
  final=$baseline
  echo "no full volume run, so the baseline is used as the final result."
  echo "The summary therefore describes the 6,668 group slice, not the whole corpus."
  echo
  $PY eval/summarise.py --final "$final"
else
  echo "final: $final (all groups)"
  echo "baseline: $baseline (6,668 group slice)"
  echo
  $PY eval/summarise.py --final "$final" --baseline "$baseline"
fi

echo
echo "written to docs/14-results-summary.md"
echo
echo "Two things it cannot know, both of which change how it should be read:"
echo "  - the judge check has not been re-run, so correctness and groundedness"
echo "    are still the optimistic figures described in docs/09-judge-check.md"
echo "  - which model the night ran on is in logs/model.txt and in every results file"
