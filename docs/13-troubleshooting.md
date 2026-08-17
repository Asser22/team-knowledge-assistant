# Troubleshooting

Section 18 of the implementation plan, with the file, switch, or command that
applies in this codebase. The plan says what to do; this says where to do it.

If you do not yet know how the pieces fit together, read `how-it-works.md` first;
most of the fixes below assume you know which stage you are in.

## Read the metrics together, not one at a time

Answer correctness on its own is not diagnostic. Section 17.4:

| Recall | Groundedness | Correctness | What it means | Where to work |
| --- | --- | --- | --- | --- |
| Low | any | Low | Search problem | Phase 5 techniques, `config.yaml` under `retrieval` |
| High | Low | Low | The model is inventing content | `src/generate/prompts.py`, turn on `verification_pass` |
| High | High | Low | The model misunderstands the content | Compare models, `eval/compare_models.py` |
| High | High | High | Working correctly | — |

**Context recall is the first metric to check when an answer is wrong.** If the
right records were never retrieved, no model could have answered correctly, and
changing the model is wasted effort.

## Symptoms

### Search misses obvious content

Likely splitting too large or too small. Inspect the pieces by reading them, then
adjust and re-ingest.

```bash
python -m scripts.demo            # prints the pieces retrieved for each question
```

Settings are in `config.yaml` under `chunking`: `chat_messages_per_piece`,
`chat_max_tokens`, `chat_overlap_pct`. Re-ingest with `--full-rebuild` after any
change, because piece identifiers change with the splitting and stale pieces would
otherwise remain.

### Arabic questions perform worse than English

Question rewriting is missing or weak. It produces a formal Arabic and an English
variant of each question, which matters because content is often written more
formally than the question.

Check `use_query_rewriting: true` in `config.yaml`. The prompt is
`QUESTION_REWRITING` in `src/generate/prompts.py`. Judge it on the `search_ar`
category in isolation, not the overall score.

### Exact names or numbers are not found

Keyword search is missing. Meaning based search is weak at exact items: a task
number, a client name, an unusual person's name.

Check `use_hybrid: true` in `config.yaml`. Confirm the sparse vector is actually
being stored: `src/search/collection.py` creates the collection with the `IDF`
modifier, which keyword scoring needs. If the collection was created without it,
recreate it and re-ingest.

### The right content is retrieved but the answer is wrong

Model comprehension. This is what Phase 8 exists for.

```bash
python eval/compare_models.py --models gemma3:12b fanar-1-9b --today 2026-08-12
```

### Answers contain unsupported statements

Weak instructions. Strengthen `ANSWER_GENERATION` in `src/generate/prompts.py` and
turn on the verification pass:

```yaml
generation:
  verification_pass: true
```

The pass is in `src/generate/answer.py`; it asks whether each statement is supported
and rewrites the answer down to the supported part.

### The model refuses when partial information exists

Instructions too strict. The four cases are implemented in
`src/generate/answer.py`: full answer, partial with the gap named, related records
only, and nothing relevant. Rules 4 and 5 of `ANSWER_GENERATION` are what produce
the partial and related cases.

If coverage is being labelled wrongly, that is `detect_coverage`. It matches
phrases in the answer, and it has been wrong before: the marker list originally
missed "does not provide a direct answer", the phrasing models most often use. Add
any new phrasing you see, with a test in `tests/test_coverage.py`.

### Counting numbers are wrong

The schema description is unclear. This has more effect on counting accuracy than
any other single choice.

Expand `src/sql/schema_description.py`: what each column means in plain words, the
possible values of status fields, how the tables relate. Add worked question and
query pairs to `WORKED_EXAMPLES`. Do this before considering a different model.

### A counting query is rejected by the safety check

The safety check is working correctly. Adjust the prompt rather than the check.

Look at `sql_rejected_reason` in the log to see what it produced. Common cases:

| Rejection | Cause | Fix |
| --- | --- | --- |
| "only SELECT statements are allowed" | The model wrote a write statement | Strengthen the rules in `SQL_GENERATION` |
| "references tables outside the allow list" | It invented a table | Make the schema description clearer about which tables exist |
| "references the tasks table N times" | A subquery or self join | Add a worked example showing the simple form |
| "was cancelled after N seconds" | A runaway query, often a join with no condition | Add a worked example with a proper join condition |

Never widen the checks to make a query pass. They are in `src/sql/safety.py` and
`src/sql/scope.py`, and a query that cannot be provably scoped is rejected on
purpose.

### A privacy test fails

The filter was not applied on some path. **Stop and fix this before anything else.**
It is a blocking condition.

```bash
pytest tests/test_privacy.py -v
```

The filter is defined once, in `src/permissions/filter.py`, and a test enforces that
it exists nowhere else. Search takes it as a required argument, so a path cannot
simply omit it. Look for a path that builds its own Qdrant filter, or a SQL query
that reached execution without `add_permission_condition`.

### Metrics dropped after loading the full data

More candidates now compete for each search. Try, one at a time:

```yaml
retrieval:
  candidates_for_rerank: 40   # was 20; more candidates reach the re-ranker
  dense_limit: 60
  sparse_limit: 60
```

If older content is being retrieved when recent content was wanted, the recency
preference exists for exactly this and is off by default:

```yaml
retrieval:
  recency_weight: 0.1
```

Judge it per category. It helps questions about current work and hurts questions
about what was agreed years ago.

### Evaluation scores look wrong

The judge model may be unreliable. Check it against your own scoring before
trusting any number it produced:

```bash
python eval/check_judge.py --results eval/results/<file>.json
```

Below about 80 percent agreement, the numbers cannot be trusted. Improve the prompts
in `eval/judge.py` or use a different judge model, then repeat the check.

### Two evaluation runs give different numbers with no change

The sampling seed should make runs repeatable. Check `generation.seed` is set in
`config.yaml` and that `--today` was passed, otherwise date questions resolve
against the real date and a run across midnight differs.

### Everything is slow

Expected at this stage, and not a concern until after the proof of concept.

On a machine with 8 GB of RAM, Gemma-3-12B runs largely on CPU and one request
occupies the whole API worker. Correctness work is fine there; every timing number
must come from the server described in section 16 of the design document.

## Services

### Qdrant does not respond

```bash
make services                    # native binary if present, Docker otherwise
bash scripts/qdrant.sh status
curl http://localhost:6333/
tail -30 logs/qdrant.log         # why it stopped, when it was the native one
```

If `docker compose` reports `docker-credential-desktop: executable file not found`,
a leftover Docker Desktop setting is pointing at a credential helper that is not
installed. Remove the `credsStore` line from `~/.docker/config.json`.

If Docker itself will not start — the daemon answering `500 Internal Server Error`,
or the log repeating `still dialing 192.168.65.x:2376: no route to host` — the
virtual machine is failing to boot, and that is worth an hour of nobody's evening.
Use the native binary instead: `bash scripts/qdrant.sh start`. It is the same Qdrant
on the same port against the same storage folder, without the VM.

If Qdrant starts and then exits immediately, read `logs/qdrant.log` for a storage
version complaint. A `qdrant_storage/` folder written by a newer Qdrant will not open
under an older one, which is why a copied storage folder is worse than no storage
folder. Move it aside and rebuild the index.

### The model does not answer

```bash
ollama list          # is the configured model present?
ollama ps            # is it loaded, and on CPU or GPU?
python -m scripts.check_setup
```

### Everything is slow, and nothing is using the processor

The signature is a process sitting at 0% CPU with a tiny resident size while work
crawls. That is not slow computation, it is paging. The embedding model and the
re-ranker are about 2.2GB each and the 4B language model is about 3.4GB; on an 8GB
machine any two of them together push the third out to swap, and each call pages the
others back in. A retrieval that takes 0.1s warm takes 30 to 55 seconds this way.

Check which it is:

```bash
ps -o %cpu,rss,etime -p <pid>   # 0% CPU and a few MB resident means paging
ollama ps                        # is a model still resident between calls?
sysctl vm.swapusage
```

What helps, in order of how much:

- Do all the retrieval first and generate afterwards, rather than alternating.
  `scripts/demo_poc.py` does this deliberately.
- Turn the re-ranker off for local work (`--set retrieval.use_reranking=false`).
  It is a memory limit, not a quality decision, and the server does not have it.
- Use a smaller generation model locally (`--model gemma3:4b`).

`generation.keep_alive` controls how long Ollama holds a model after a call.
Unset is Ollama's own five minutes, which is right on the server. Setting it to `0`
frees the memory immediately but reloads on every call, and under memory pressure a
reload can exceed Ollama's own startup patience — that failure looks like
`timed out waiting for llama-server to start`. It is retried automatically now, but
a very short value trades one problem for another. Leave it unset unless you have
measured that it helps.

### An evaluation run failed part way through

It no longer loses the run: a question that raises is recorded, scored zero, and
listed at the end, and the results file is still written. Transient Ollama failures
are retried three times with backoff before that happens. If questions are failing,
read the reasons printed in the summary rather than the overall score — a zero from
a crash and a zero from a wrong answer mean very different things.

### Re-ranking makes retrieval worse

Before concluding that, check whether the re-ranker is ranking at all. Under memory
pressure it returns plausible numbers that are wrong, with no exception raised — see
`docs/01-status.md`. Every re-ranking measurement taken on the 8GB laptop was void for
this reason, including the conclusion that re-ranking "hurt retrieval". **On the Mac
mini it passes both checks and measurably helps** — recall 0.91 to 0.95, time
questions 0.40 to 0.60 — so if you see it hurting, suspect the machine first.

```bash
python -m scripts.check_reranker                            # on an idle machine
python -m scripts.check_reranker --with-model gemma3:12b    # under the real load
```

The second is the one that matters. An evaluation run holds the language model,
BGE-M3 and the re-ranker at once, and that is the pressure that causes the failure,
so a check on an idle machine answers a question nobody asked. If it passes idle and
fails loaded, either free memory or run on a smaller generation model and say which
in the results label.

### Every entry point in .venv/bin says "no such file or directory"

The virtual environment was copied from another machine. It records absolute paths
to the interpreter that built it, and on a machine where that path does not exist
every script in `.venv/bin` fails this way — which reads as a broken project rather
than a broken symlink.

```bash
cat .venv/pyvenv.cfg   # if "command = ..." names a path that is not here, that is it
rm -rf .venv && make setup
```

### Anything else

`python -m scripts.check_setup` verifies every item in the section 4.4 gate and says
which one failed. Before an unattended run, `python -m scripts.check_services` is the
faster and more relevant one.
