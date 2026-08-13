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
make services        # starts the Docker runtime if needed, waits for Qdrant
curl http://localhost:6333/
```

If `docker compose` reports `docker-credential-desktop: executable file not found`,
a leftover Docker Desktop setting is pointing at a credential helper that is not
installed. Remove the `credsStore` line from `~/.docker/config.json`.

### The model does not answer

```bash
ollama list          # is the configured model present?
ollama ps            # is it loaded, and on CPU or GPU?
python -m scripts.check_setup
```

### Anything else

`python -m scripts.check_setup` verifies every item in the section 4.4 gate and says
which one failed.
