# Commands

Appendix H, plus the additions this implementation needed. Most have a `make`
shortcut; see the `Makefile`.

## Services

```bash
make services                 # Qdrant on 6333, natively if it can, in Docker otherwise
make services-stop
ollama serve                  # usually already running
```

Qdrant runs either way and nothing in the project can tell them apart.

```bash
bash scripts/qdrant.sh start  # the release binary, no virtual machine
bash scripts/qdrant.sh status
bash scripts/qdrant.sh stop

docker compose up -d          # the same Qdrant on 6333 and 6334, in Docker
docker compose down
colima start                  # only if Docker Desktop is not installed
```

The native binary is preferred on a development machine: Docker Desktop puts Qdrant
in a virtual machine that claims several gigabytes, which on a 16GB machine is memory
the language model and the re-ranker need. `docker-compose.yml` stays because the
TaskedIn server will use it. Storage is `qdrant_storage/` in both cases: a folder
written by one Qdrant version may refuse to open under an older one, so rebuild the
index rather than copying the folder between machines.

## Models

```bash
ollama pull gemma3:12b
ollama pull gemma3:4b                # the fallback on a machine 12b is too slow for
ollama pull gemma3:27b               # only if the hardware allows
ollama pull hf.co/mradermacher/Fanar-1-9B-Instruct-GGUF:Q4_K_M   # Phase 8
python -m scripts.download_models    # BGE-M3 and BGE-reranker-v2-m3
```

## Verify the environment

```bash
python -m scripts.check_setup        # the section 4.4 gate; loads both models, minutes
python -m scripts.check_services     # is this machine ready to be left running? seconds
bash scripts/smoke_test.sh           # one question of every kind, end to end
```

`check_setup` is the gate before a phase. `check_services` is the gate before an
unattended run: services up, models on disk, data present, disk space, and whether
the machine is going to fall asleep. `smoke_test.sh` is the one that catches a
package version changing underneath the project: it indexes 400 groups into a
scratch collection, runs a search, counting, privacy, unanswerable and time question
through the whole pipeline, and deletes everything it made.

```bash
python -m scripts.check_reranker                       # is it ranking, or out of memory?
python -m scripts.check_reranker --with-model gemma3:12b   # the same, under real load
python -m scripts.check_routing                        # does the model router earn its cost?
python -m scripts.check_counting                       # counting accuracy alone, in 2 minutes
```

## Phase 0, exploring the data

```bash
python -m scripts.explore_data --tasks data/tasks.json --chat data/chat.json
```

Writes `docs/03-phase0-data-summary.md`, covering the six points in section 6.2. Field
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
# the skeleton leaves each answer blank; fill them in from the records, then:
python eval/validate_testset.py --database data/taskedin.db
```

`eval/testset.json` holds the 55 real questions. Always pass `--database`: as well as
the Phase 1 composition rules, it confirms every asker can actually see the evidence
their question depends on, and that the privacy questions name tasks the asker really
cannot see. Both mistakes are easy to make by hand and neither shows up as an error
when the evaluation runs: the first reads as a retrieval failure, and the second
reports the privacy filter working when nothing was ever withheld.

## Ingestion

The real TaskedIn data comes as a SQL Server dump, which is loaded into SQLite once
and then read directly:

```bash
python -m scripts.load_sqlserver_dump        # scriptAI.sql -> data/taskedin.db

# the demonstration slice
python -m src.ingest.run --taskedin-db data/taskedin.db \
  --limit 400 --collection taskedin_poc --full-rebuild

# everything, with progress. Measured at 13.6 task groups a second on the Mac mini,
# so roughly four hours for all 165,838. Batched, so memory stays flat.
python -m src.ingest.run --taskedin-db data/taskedin.db \
  --collection taskedin_full --full-rebuild --progress
```

`--batch-size` (default 500) is how many task groups are read, built and indexed at
a time. It bounds memory, so a full run costs no more than a small one. It does not
change what ends up indexed.

`--include-reporters` treats being a reporter as granting read access. Off by
default; see question 1 in `docs/03-phase0-data-summary.md`.

Then check the Phase 2 gate against what was actually indexed:

```bash
python -m scripts.check_index --collection taskedin_full
```

For flat exports, the format is detected: JSON, JSON Lines, CSV, TSV, Excel, or a
Firebase style object keyed by id.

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

On the real data, which is the one to show anybody:

```bash
python -m scripts.demo_poc                 # retrieval, privacy and counting
python -m scripts.demo_poc --with-answers  # also generates the answers
python -m scripts.demo_poc --rerank        # include re-ranking; slow on 8GB
python -m scripts.demo_poc --collection taskedin_full --first 5075 --second 9001
```

The questions are curated for identities 9001 and 9002, so `--first` and `--second`
matter when pointing it at a different collection. It checks that both identities
actually have content there and says so if it has to fall back. Read
`docs/07-poc-demo.md` covers what it shows and what it does not.

Against the synthetic fixtures, which needs no data:

```bash
python -m scripts.demo                # retrieval and privacy, no language model needed
python -m scripts.demo --with-model   # also generates the answers
python -m scripts.demo --skip-ingest  # reuse the collection from a previous run
```

Both run the Phase 10 demonstration shape: a dialect question, a mixed language
question, a counting or time question, a question the data cannot answer, and the
same question asked by two identities returning different results.

## Querying the database, and checking an answer by hand

Nothing here calls a model except `check`, and nothing here can write.

```bash
python -m scripts.db schema                       # tables, columns, row counts
python -m scripts.db states                       # which states are used, and which never are
python -m scripts.db user <id>                    # one person's totals, from hand-written queries
python -m scripts.db sql "SELECT ..."             # any read-only query
python -m scripts.db sql --file question.sql
python -m scripts.db check "<question>" --user <id>
```

`check` is the one to reach for when a number looks wrong. It prints the query the
model wrote, the query that actually ran once the permission scope was added, the
result, and the plain description shown beside it. The second query pastes straight
into `sql` with the identifier substituted, so any answer can be reproduced without
trusting the pipeline.

`--user` defaults to the identity with the most completed work in whatever database
is loaded, so no employee number appears anywhere in this repository. An identity that
is in neither role on any task is refused rather than totalled as zeros, because four
zeros read as a fact about a person.

A query printed by `check` still contains `:permitted_user_id`. Pass `--user` to `sql`
and it is supplied, so what runs is character for character what the pipeline ran:

```bash
python -m scripts.db sql --user <id> "SELECT ... :permitted_user_id ..."
```

`user <id>` computes the same totals independently and states the invariant that
holds between them: work completed can never exceed work assigned.

## Evaluation

```bash
python eval/run_eval.py --label "added reranking"
python eval/compare.py baseline.json 2026-08-20-added-reranking.json
python eval/check_judge.py --results eval/results/2026-08-20-baseline.json
```

### Counting precision

Accuracy alone is a weak signal on a counting question. A query with the wrong
conditions can reach the right number by coincidence, and a query with the right
conditions can be reported under a description that says something else. Both have
happened here, which is what this measures.

```bash
python -m eval.counting_precision
python -m eval.counting_precision --out eval/results/counting-precision.json
```

Three measures per question, reported separately: whether the number matches a
reference query written by hand, whether the query that ran carries the same
conditions as that reference, and whether the sentence displayed beside the number
names them. A question is precise only when all three hold.

The reference queries are re-checked against the database on every run, so an
expectation that no longer matches the data is reported as a stale test set rather
than as a failure of the system.

### Hard questions

```bash
python -m eval.hard_questions --first <id> --second <id>
```

Eighteen properties, each one a fault a deliberately awkward question exposed. These
check what must not happen rather than what the answer should be, because most of these
questions have no single right answer: a subject this data does not hold never gets a
number, capitals do not change an answer, no answer reports a negative duration, a date
that does not exist is not counted as zero, and "overdue" gives the same figure in all
three of its phrasings.

The questions carry no real subject matter. Anything topical in them is invented, and
no check depends on what the records contain.

### Regression

```bash
python -m eval.regression --first <id> --second <id>
```

Every question that was once answered wrongly, re-asked with the answer the round
that fixed it settled on. Twenty-nine of them, end to end, with the model in the loop.

This exists because the danger is no longer a fault nobody found; it is a fix that
undoes an older fix. Two have already come close. Making "overdue" count as a period
would have switched off the invented-range guard for exactly those questions, and
taking EndDate out of that guard had to be checked against the case the guard exists
for. Both were caught by a test rather than by reading the code.

The expected counts are written down rather than recomputed, deliberately. If one
changes because the data changed, this should fail and be looked at rather than
quietly agreeing with itself.

### The permission filter, against every identity

```bash
python -m eval.privacy_at_scale
python -m eval.privacy_at_scale --sample 200
```

Every identity appearing as a creator or an assignee, compared against what the rule
says each should see. Both directions are reported: a filter can fail by showing too
much or by hiding too much, and only the first is a breach while both are faults.

The full run is 1,491 identities and takes about 90 seconds. The sample is for a quick
check after a change, not a replacement for the full run before a release.

### Every identity the interface offers

```bash
python -m eval.demo_users
python -m eval.demo_users --users <id> <id>
```

The interface lets whoever is presenting switch between several people, and an answer
that is right for one is not evidence about any of the others. The fault that reported
622 completed tasks for somebody holding 238 was invisible for the identity it was
first tested on.

This asks each of them the demonstration questions, checks every figure against the
hand-written totals in `src/sql/totals.py`, checks that the sentence the interface
prints above a figure states the same number, and checks that asking as one identity
about another is refused rather than answered.

Expected values are computed from the database at the time of the run, so nothing here
goes stale as the data changes. It takes about forty seconds per question.

### Consistency

```bash
python -m eval.consistency
python -m eval.consistency --users <id> <id>
```

Whether the answers agree with each other, which no per-question metric checks. Every
count can be right on its own while the set of them is nonsense: 622 completed tasks
for somebody holding 238 was two correct queries and one impossible pair.

It asks the same question several ways and then checks what must hold between the
answers. Completed never exceeds assigned. Neither exceeds what the person can see.
English and Arabic return the same number, and so do two English phrasings of the same
question.

That last check is the one that earns its place. It found a query that failed to run
on one phrasing out of five, where the other four answered correctly and any
single-question run would have looked fine.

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
python eval/compare_models.py --today 2026-08-16 \
  --models gemma3:12b hf.co/mradermacher/Fanar-1-9B-Instruct-GGUF:Q4_K_M \
  --collection taskedin_full --db-url "sqlite:///data/taskedin.db"
```

Runs the same test set through each model with retrieval, prompts, chunking, and the
date all held fixed, and prints correctness per language category. The script
enforces "only the model changes" rather than trusting you to remember it, and it
does not swap the judge between candidates, so every candidate is marked by the same
yardstick.

Fanar is QCRI's Arabic-first model, which is the point of the comparison. It is not
in the Ollama library, so it comes from the Hugging Face GGUF build at Q4_K_M, the
same quantisation class as `gemma3:12b`, so what is compared is the models rather
than the quantisations.

**Pass `--collection` and `--db-url`.** Without them the comparison searches whatever
`config.yaml` names, which is not the collection the rest of the measurements used,
and every counting question scores zero for want of a database. Two models compared
on the wrong corpus is not a model comparison.

`--sql-model` tests Phase 8 Step 5: using a different model for query generation when
the one best at Arabic writes weaker SQL. `--judge-model` names one judge for the
whole comparison, for a machine that cannot finish with the configured one.

Recall should come out near identical across models. Retrieval does not depend on the
generation model, so a large difference means something else changed and the
comparison is not valid.

### Phase 10, the results summary

```bash
python eval/summarise.py --baseline 2026-08-20-baseline.json --final 2026-09-01-final.json
```

Writes `docs/13-results-summary.md`: every metric against its target, the improvement
from baseline to final, what was chosen, what each Phase 5 technique contributed, and
the statement of limits. Two places need a human: the reason for the model choice and
the per technique figures from the results log.

### Measuring one Phase 5 technique

Each technique has a switch in `config.yaml` under `retrieval`: `use_hybrid`,
`use_reranking`, `use_query_rewriting`, `use_parent_expansion`, `use_date_filter`.
Turn exactly one off, run the evaluation, compare, then put it back.

Use `--set` rather than editing `config.yaml`, so the file keeps describing what the
server runs and a recorded result cannot be attributed to a file that has since
changed:

```bash
python eval/run_eval.py --label "all techniques" --today 2026-08-12
python eval/run_eval.py --label "without reranking" --today 2026-08-12 \
  --set retrieval.use_reranking=false
python eval/compare.py 2026-08-20-all-techniques.json 2026-08-20-without-reranking.json
```

`--set` takes any dotted setting path and reads the value as the type it looks like,
so `false` is a boolean rather than a truthy string. `--model` and `--judge-model`
are shorthands for the two most common overrides. Every switch and every override is
recorded in the results file, so which configuration produced a number is never in
doubt.

`check_judge.py` is the Phase 3 Step 4 check: score ten answers yourself and see how
often the judge agreed. Do this before trusting any number it produces.

To make date questions reproducible across runs, fix the date:

```bash
python eval/run_eval.py --label "baseline" --today 2026-08-12
```

## The overnight queue

Every experiment still open, in the order that loses the least if the night runs out.
This lists the commands; what each step decides is in `docs/08-results-log.md`.

```bash
bash scripts/smoke_test.sh                              # first, and it takes minutes
caffeinate -dimsu bash scripts/overnight.sh             # then leave it
bash scripts/overnight.sh --from 10                     # resume one step
```

`caffeinate` is not optional. A machine that sleeps after an hour turns a twelve hour
queue into a one hour one, and the only symptom in the morning is a summary that
stops mid-step with nothing in any log.

In the morning:

```bash
cat logs/summary.txt        # one line per step: ok, FAILED, or SKIPPED and why
cat logs/comparisons.txt    # every experiment against the baseline, already paired
cat docs/13-results-summary.md # the Phase 10 page
```

The queue builds those last two itself, at the end. It pairs the runs and reports
them; it does not interpret them, and the judge check still needs a person.

```bash
bash scripts/compare_runs.sh   # rebuild the comparisons on their own
bash scripts/build_summary.sh  # rebuild the summary on its own
```

## Environment variables

| Variable | Purpose |
| --- | --- |
| `TASKEDIN_DEV_AUTH` | Enables the development identity header. Never set in production |
| `TASKEDIN_DB_URL` | Read-only connection for the counting path |
| `TASKEDIN_ADMIN_USER_IDS` | Comma separated, may trigger ingestion |
| `TASKEDIN_TASKS_FILE`, `TASKEDIN_CHAT_FILE` | Data source for `/admin/ingest` |
| `QDRANT_URL`, `OLLAMA_HOST` | Override the service URLs from `config.yaml` |
| `QDRANT_COLLECTION` | Which collection to search. `config.yaml` names the one the server builds; local data sits in `taskedin_poc` or `taskedin_full` |

To run the API against the real data on this machine, all three matter. Without the
collection the API searches an empty index and answers everything with "I found
nothing", which looks like a broken system rather than a misconfigured one, `/health` reports the collection as `empty` rather than `ok` for exactly that case.

```bash
TASKEDIN_DEV_AUTH=1 \
TASKEDIN_DB_URL="sqlite:///data/taskedin.db" \
QDRANT_COLLECTION=taskedin_full \
TASKEDIN_MODEL=gemma3:4b \
.venv/bin/uvicorn src.api.main:app --port 8000

curl -s localhost:8000/health
curl -s localhost:8000/ask -H 'x-taskedin-dev-user: 9001' \
  -H 'content-type: application/json' -d '{"question": "ايه موضوع جرد المخزن؟"}'
```

The identity header is `x-taskedin-dev-user` and only works with `TASKEDIN_DEV_AUTH`
set. `TASKEDIN_MODEL` moves generation, SQL writing and judging onto one model
without editing `config.yaml`, which records what the server runs: the 12B model
takes over ten minutes per answer on a small machine.

## The chat page

```bash
make web        # then open http://localhost:8000
```

One HTML file served by the API, with no build step. `config.yaml` already names the
collection the page searches, so unlike the raw API example above it needs no
`QDRANT_COLLECTION`.

It adds two routes, both only for this mode:

| Route | What it is for |
| --- | --- |
| `POST /ask/stream` | The same answer as `POST /ask`, preceded by one event per stage as that stage begins |
| `GET /identities` | Who the page offers to ask as. Refused with 404 unless `TASKEDIN_DEV_AUTH` is set |

`GET /identities` names who to send as, so nothing here has to hardcode a number:

```bash
USER_ID=$(curl -s localhost:8000/identities | python3 -c 'import json,sys; print(json.load(sys.stdin)["identities"][0])')

curl -sN localhost:8000/ask/stream -H "x-taskedin-dev-user: $USER_ID" \
  -H 'content-type: application/json' -d '{"question": "how many tasks are assigned to me"}'
```

The stages are emitted by the code about to do each piece of work, not timed against a
guess, so the forty second pause a counting question spends inside "writing a database
query" is visibly where the time goes. `POST /ask` is unchanged and still the interface
anything else should build on.

Pass `conversation_id` from a previous answer to ask a follow-up. A counting question
that points back at an earlier one, on "of those", "of them" or "منهم", is answered
against that earlier question and refused when there is none.

Counting answers carry one extra field, `headline`: the figure said as a sentence,
composed from the criteria the counting path produced. `answer` is untouched, because
`scripts/ask.py`, `eval/regression.py` and the question suite all read the figure from
its first line.

## The canary set

```bash
python -m eval.run_eval --label "what changed" --testset eval/testset-canary.json \
  --today 2026-08-27 --collection taskedin_full --db-url "sqlite:///data/taskedin.db"
```

Thirty-four questions: the fifteen that are not fully correct, and nineteen that are,
chosen to cover what a change is most likely to break. All five unanswerable questions
are in it deliberately, because the failure worth catching early is the system starting
to answer one of them.

It runs in about forty minutes against seventy-five for both full sets, which is the
difference between trying four things in an evening and trying one. A change that does
not improve the fifteen without costing any of the nineteen does not need a full run to
be rejected.

Two runs of it on the same code produce byte-identical answers, so any difference
between two runs is the change between them and nothing else.

## Measuring one thing without an evaluation run

A full run is fifty minutes and touches retrieval, generation and judging. When the
change can only affect one of those, that is the wrong instrument, slow enough that
you stop iterating.

```bash
python -m scripts.check_counting     # the ten counting questions, ~2 min
python -m scripts.check_routing      # routing over all 55 questions, seconds
python -m scripts.check_reranker     # is the re-ranker ordering at all
```

`check_counting` re-derives every expected number from the database through the test
set's own `verification_query` before comparing, so a stale test set is reported as a
stale test set rather than as a system failure. It prints the generated SQL for each
failure, because the number alone never says why.

## Re-scoring recorded runs after a scoring bug

```bash
python -m scripts.rescore_refusals           # show what would change
python -m scripts.rescore_refusals --apply   # write it
```

Unanswerable questions are scored in code by looking for a refusal phrase, and that
detector has been wrong. When it is fixed, the recorded runs can be corrected without
re-running anything: the answers are stored and the detector is deterministic.

Each corrected file keeps its original figures under a `rescored` key. Results are
never overwritten here, so a run whose numbers were quoted somewhere stays
reconcilable with what was quoted.

## The experiment queue

```bash
bash scripts/overnight.sh          # the Phase 5 single-variable experiments
bash scripts/overnight.sh --resume # continue after an interruption
bash scripts/install_services.sh   # hand Qdrant and the queue to launchd
```

Each step logs to `logs/NN-name.log` and appends a line to `logs/summary.txt`, so a
night that ran unattended is read from one file. A step declares what it needs and is
skipped if that failed, so a broken index costs the runs that needed it rather than the
night.

Two evaluations must not overlap: each holds the language model, BGE-M3 and the
re-ranker at once, and that memory pressure is what made the re-ranker return silently
wrong scores on the 8GB machine.
