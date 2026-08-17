#!/usr/bin/env bash
# Runs one question of every kind through the whole system before committing a night
# to it.
#
#   bash scripts/smoke_test.sh
#
# The overnight queue's own gates check that the services are up and that the models
# load. They do not check that a question can travel from the test set through
# routing, retrieval, permission filtering, generation and judging and come back
# scored — and that is the path that breaks when a package version changes underneath
# the project, which is exactly what happens when it moves to a new machine.
#
# So this indexes a small slice into a scratch collection and runs a five-question
# test set through it: one search, one counting, one privacy, one unanswerable and one
# time question, which are the five kinds that behave differently downstream. Five
# questions on a small index takes minutes. It is the difference between finding out
# now and finding out at two in the morning.
#
# It uses gemma3:4b regardless of what the night will use, because it is checking that
# the plumbing works, not measuring anything. Nothing it writes is a result, and the
# scratch collection is deleted at the end.

set -u
cd "$(dirname "$0")/.." || exit 1

PY=.venv/bin/python
DB=data/taskedin.db
SCRATCH=taskedin_smoke
# Under data/, which is git-ignored: the questions quote real task titles.
TESTSET=data/smoke-testset.json

fail() { echo; echo "SMOKE TEST FAILED: $1"; exit 1; }

echo "=== 1. services ==============================================="
bash scripts/qdrant.sh ensure || fail "Qdrant would not start"
curl -sf -m 5 http://localhost:11434/api/tags >/dev/null || fail "Ollama is not answering"
echo

echo "=== 2. the five questions ====================================="
$PY - "$TESTSET" <<'EOF' || exit 1
"""One entry per category that behaves differently downstream.

A search question exercises retrieval, the judge and citations; a counting question
the SQL path; a privacy test the permission filter; an unanswerable one the refusal
handling; a time question the date filter. A smoke test made only of search questions
would miss four of the five ways this can break.
"""
import json, sys
from pathlib import Path

entries = json.loads(Path("eval/testset.json").read_text(encoding="utf-8"))

chosen, seen = [], set()
for wanted in ("search", "counting", "privacy", "unanswerable", "time"):
    for entry in entries:
        if entry.get("category") == wanted and entry["id"] not in seen:
            chosen.append(entry)
            seen.add(entry["id"])
            break

missing = {"search", "counting", "privacy", "unanswerable", "time"} - {e["category"] for e in chosen}
if missing:
    sys.exit(f"the test set has no {', '.join(sorted(missing))} question to smoke test with")

out = Path(sys.argv[1])
out.write_text(json.dumps(chosen, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"  {out}: " + ", ".join(f"{e['id']} ({e['category']})" for e in chosen))
EOF
echo

echo "=== 3. index a small slice ===================================="
$PY -m src.ingest.run --taskedin-db "$DB" --limit 400 \
    --collection "$SCRATCH" --full-rebuild || fail "ingestion"
$PY -m scripts.check_index --collection "$SCRATCH" --sample 2 || fail "the Phase 2 gate"
echo

echo "=== 4. the whole pipeline, end to end ========================="
# Every question is expected to be reachable, not to be answered correctly: the
# slice is 400 groups and the evidence for most questions is not in it. What is
# being checked is that each question returns a score rather than a traceback.
$PY -u eval/run_eval.py --label "smoke-test" --testset "$TESTSET" \
    --collection "$SCRATCH" --db-url "sqlite:///$DB" \
    --model gemma3:4b --judge-model gemma3:4b --today 2026-08-16 \
    || fail "the evaluation run"
echo

echo "=== 5. the reporting the morning depends on ==================="
latest=$(ls -t eval/results/*-smoke-test.json 2>/dev/null | head -1)
[ -n "$latest" ] || fail "the run wrote no results file"
grep -q '"FAILED"\|Traceback' "$latest" && fail "the results file records a crash"
$PY eval/compare.py "$latest" "$latest" >/dev/null || fail "eval/compare.py"
$PY eval/summarise.py --final "$latest" --output /dev/null >/dev/null \
    || fail "eval/summarise.py"
echo "  compare.py and summarise.py both run against the result"
echo

echo "=== 6. clean up =============================================="
$PY - "$SCRATCH" <<'EOF'
import sys

sys.path.insert(0, ".")  # run from the project root by the cd at the top
from src.search import collection
client = collection.get_client()
client.delete_collection(sys.argv[1])
print(f"  deleted the scratch collection {sys.argv[1]}")
EOF
rm -f "$TESTSET" "$latest"
echo "  removed the smoke test's test set and result, which are not results"
echo

echo "SMOKE TEST PASSED. Every path the night uses works on this machine."
