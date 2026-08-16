# Commands

Appendix H, plus the additions this implementation needed. Most have a `make`
shortcut; see the `Makefile`.

## Services

```bash
docker compose up -d          # Qdrant on 6333 and 6334
docker compose down
colima start                  # only if Docker Desktop is not installed
ollama serve                  # usually already running
```

`make services` starts the Docker runtime if needed, brings up Qdrant, and waits
until it responds.

## Models

```bash
ollama pull gemma3:12b
ollama pull gemma3:27b               # only if the hardware allows
python -m scripts.download_models    # BGE-M3 and BGE-reranker-v2-m3
```

## Verify the environment

```bash
python -m scripts.check_setup        # the section 4.4 gate
```

## Phase 0, exploring the data

```bash
python -m scripts.explore_data --tasks data/tasks.json --chat data/chat.json
```

Writes `docs/phase0-data-summary.md`, covering the six points in section 6.2. Field
names differ between exports, so the flags let you point it at the real ones:

```bash
python -m scripts.explore_data \
  --tasks data/tasks.json \
  --chat data/chat.json \
  --status-field state \
  --task-text-fields title,body \
  --chat-text-field message
```

## Phase 1, the test set

```bash
python -m scripts.build_testset_skeleton --tasks data/tasks.json --chat data/chat.json
# fill in every TODO by hand, then:
python eval/validate_testset.py
```

## Ingestion

The export format is detected: JSON, JSON Lines, CSV, TSV, Excel, or a Firebase
style object keyed by id. A `.sql` dump must be loaded into a database first, and
the error says how.

```bash
python -m src.ingest.run --tasks-file data/tasks.csv --chat-file data/chat.json --limit 500
python -m src.ingest.run --tasks-file data/tasks.json --since 2026-08-01
python -m src.ingest.run --tasks-file data/tasks.json --full-rebuild

make ingest-fixtures          # the synthetic fixtures, for a working demonstration
```

When the export's column names differ from the internal ones, pass the mapping
rather than editing code. `scripts/explore_data.py` drafts it:

```bash
python -m src.ingest.run --tasks-file data/tasks.csv \
  --field-map '{"id": "task_id", "owner": "creator_id"}' --full-rebuild

# or, once it gets long, from a file
python -m src.ingest.run --tasks-file data/tasks.csv --field-map data/field-map.json
```

`--limit` keeps early phases on a small slice, per ground rule 7. `--since` makes
updates incremental. `--full-rebuild` deletes and recreates the collection.

## The application

```bash
uvicorn src.api.main:app --reload --port 8000
```

Asking a question needs an identity. Until the TaskedIn login integration exists,
development mode takes it from a header:

```bash
export TASKEDIN_DEV_AUTH=1
curl -X POST http://localhost:8000/ask \
  -H 'Content-Type: application/json' \
  -H 'x-taskedin-dev-user: user_alice' \
  -d '{"question": "احنا اتفقنا على إيه مع العميل بخصوص تاريخ التسليم؟"}'
```

Without `TASKEDIN_DEV_AUTH` the endpoint refuses every request, because a question
that cannot be attributed to a user cannot be filtered.

## Tests

```bash
pytest -q -m "not integration"    # fast, no models needed
pytest -q                         # everything
pytest tests/test_privacy.py -v   # blocking
pytest tests/test_sql_safety.py tests/test_counting.py tests/test_query_timeout.py -v  # blocking
```

### Automatic checking

Appendix F.6 requires the tests to run on every change, with privacy and safety
failures blocking. Install the hook once:

```bash
make hooks
```

Every commit then runs lint, the privacy and safety tests, and the unit tests, and
refuses to commit anything under `data/`. Integration tests are left out of the
hook because they load the models and take minutes; run `make test-all` before any
change to chunking, retrieval, prompts, or models, and record an evaluation run
afterwards.

`.github/workflows/checks.yml` runs the same checks once the repository has a
remote, with privacy and safety as a separate blocking job.

## The demonstration

```bash
python -m scripts.demo                # retrieval and privacy, no language model needed
python -m scripts.demo --with-model   # also generates the answers
python -m scripts.demo --skip-ingest  # reuse the collection from a previous run
```

Runs the Phase 10 demonstration shape against the synthetic fixtures: a dialect
question, a mixed language question, a time period question, a question the data
cannot answer, and the same question asked by two identities returning different
results.

## Evaluation

```bash
python eval/run_eval.py --label "added reranking"
python eval/compare.py baseline.json 2026-08-20-added-reranking.json
python eval/check_judge.py --results eval/results/2026-08-20-baseline.json
```

### Checking the harness itself

Before trusting any number, confirm the harness runs. `eval/testset.fixtures.json` is
an 18 question set written against the synthetic fixtures, with every counting number
verified by running its own verification query and every privacy question checked to
confirm the forbidden task is genuinely invisible to the asker.

```bash
make ingest-fixtures
python eval/run_eval.py --label "harness check" \
  --testset eval/testset.fixtures.json --today 2026-08-13 \
  --db-url "sqlite:///data/fixtures.db"
```

The scores do not matter; that the run completes, computes every metric, writes a
result file, and enforces the privacy gate does. It also serves as a worked example of
the test set format for Phase 1.

### Phase 8, comparing models

```bash
python eval/compare_models.py --models gemma3:12b fanar-1-9b --today 2026-08-12
```

Runs the same test set through each model with retrieval, prompts, chunking, and the
date all held fixed, and prints correctness per language category. The script
enforces "only the model changes" rather than trusting you to remember it, and it
does not swap the judge, so every candidate is marked by the same yardstick.

`--sql-model` tests Phase 8 Step 5: using a different model for query generation when
the one best at Arabic writes weaker SQL.

Recall should come out near identical across models. Retrieval does not depend on the
generation model, so a large difference means something else changed and the
comparison is not valid.

### Phase 10, the results summary

```bash
python eval/summarise.py --baseline 2026-08-20-baseline.json --final 2026-09-01-final.json
```

Writes `docs/results-summary.md`: every metric against its target, the improvement
from baseline to final, what was chosen, what each Phase 5 technique contributed, and
the statement of limits. Two places need a human: the reason for the model choice and
the per technique figures from the results log.

### Measuring one Phase 5 technique

Each technique has a switch in `config.yaml` under `retrieval`: `use_hybrid`,
`use_reranking`, `use_query_rewriting`, `use_parent_expansion`, `use_date_filter`.
Turn exactly one off, run the evaluation, compare, then put it back.

```bash
# with everything on
python eval/run_eval.py --label "all techniques" --today 2026-08-12
# then set use_reranking: false in config.yaml
python eval/run_eval.py --label "without reranking" --today 2026-08-12
python eval/compare.py 2026-08-20-all-techniques.json 2026-08-20-without-reranking.json
```

Every switch is recorded in the results file, so which configuration produced a
number is never in doubt.

`check_judge.py` is the Phase 3 Step 4 check: score ten answers yourself and see how
often the judge agreed. Do this before trusting any number it produces.

To make date questions reproducible across runs, fix the date:

```bash
python eval/run_eval.py --label "baseline" --today 2026-08-12
```

## Environment variables

| Variable | Purpose |
| --- | --- |
| `TASKEDIN_DEV_AUTH` | Enables the development identity header. Never set in production |
| `TASKEDIN_DB_URL` | Read-only connection for the counting path |
| `TASKEDIN_ADMIN_USER_IDS` | Comma separated, may trigger ingestion |
| `TASKEDIN_TASKS_FILE`, `TASKEDIN_CHAT_FILE` | Data source for `/admin/ingest` |
| `QDRANT_URL`, `OLLAMA_HOST` | Override the service URLs from `config.yaml` |
