# Reproducing the results

Every number in `docs/08-results-log.md` came from a command in this file, on the data
in `scriptAI.sql`. This is what to run to get the same numbers, and what to expect when
they differ.

## What you need that is not in this repository

Three things, all excluded deliberately because the sample is covered by a
non-disclosure agreement and this repository is hosted externally.

| | What it is | How to get it |
| --- | --- | --- |
| `data/scriptAI.sql` | The 1.3GB SQL Server dump of the task database | You have it |
| `eval/testset.json` | 55 questions with verified answers, written by reading real records | Ask for it directly. It quotes real task content, so it is transferred locally, never through this repository |
| `eval/testset-recent.json` | 26 held-out questions on 2025 to 2026 records | Same |

Without the test sets everything runs and nothing can be scored against the published
numbers, because the questions are the measuring instrument. `eval/testset.fixtures.json`
is committed and exercises the whole harness end to end against synthetic fixtures, so
you can confirm the machinery works before the real questions arrive.

## Setup

Python 3.11 or later. 3.12.13 produced the published numbers.

```bash
python3 --version
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt        # versions pinned; see the note in that file
```

Versions are pinned because an unpinned install has already broken this project once:
transformers 5 removed a tokeniser method that FlagEmbedding's reranker calls.
`requirements-lock.txt` holds the full transitive freeze if you need an exact rebuild.

```bash
python -m scripts.download_models      # BGE-M3 and BGE-reranker-v2-m3
ollama pull gemma3:12b                 # generation, judging and SQL
make services                          # Qdrant on 6333, native binary or Docker
python -m scripts.check_setup          # verifies the environment gate
```

## Loading the data

```bash
cp /path/to/scriptAI.sql data/
python -m scripts.load_sqlserver_dump  # produces data/taskedin.db, about 20 minutes
```

The loader reports how many rows it read against the `INSERT` count in the dump. Those
figures must agree. They did not once: multi-line `INSERT` statements were being treated
as one statement per line and 40% of the content was skipped silently, which is why the
check now exists.

## Building the index

```bash
python -m src.ingest.run --taskedin-db data/taskedin.db \
    --collection taskedin_full --full-rebuild --progress
```

All 165,838 live task groups, four hours forty-four minutes on an M4 Mac mini, 290,903
pieces. Batched and resumable, memory flat throughout. Re-running does not duplicate.

## Reproducing a published number

Two things must be passed or the run is not comparable.

```bash
python eval/run_eval.py --label "reproduction" \
    --collection taskedin_full \
    --db-url "sqlite:///data/taskedin.db" \
    --model gemma3:12b --judge-model gemma3:12b \
    --today 2026-08-16
```

- `--today 2026-08-16` fixes the reference date. Questions asking about "last month"
  resolve against it, so a different date silently changes what the correct answer is.
- No `--set` overrides. `config.yaml` holds the configuration the published numbers came
  from; overriding anything measures something else, and the results file records what
  was overridden precisely so this cannot be confused later.

For the held-out set add `--testset eval/testset-recent.json`.

Expected, on the full corpus:

| Measure | Tuning set | Held-out |
| --- | --- | --- |
| Context recall | 0.96 | 0.81 |
| Groundedness | 0.92 | 0.93 |
| Answer correctness | 0.98 | 0.85 |
| Counting accuracy | 1.00 | 0.88 |
| Privacy pass rate | 1.00 | 1.00 |

## Why your numbers may differ, in order of likelihood

**Counting accuracy, context recall and the privacy rate should reproduce exactly.**
They are computed from evidence identifiers, exact numbers checked against the database,
and what retrieval returned. No model judges them. If any of those three moves,
something real changed.

**Groundedness and answer correctness are produced by a model judging a model**, and
will vary by a point or two between runs on identical inputs. `generation.seed` is fixed
at 42 and temperature is 0.1, which narrows the variation without removing it. Treat a
difference under about 0.03 in those two as noise; that is roughly the resolution this
test set can support, and it is why single-variable experiments were run rather than
comparing configurations changed several ways at once.

**Hardware changes the model, and the model changes the numbers.** On an 8GB machine
gemma3:12b runs mostly on CPU at over ten minutes per answer, and the re-ranker returns
silently wrong scores under memory pressure without raising anything. Run
`python -m scripts.check_reranker --with-model gemma3:12b` first: it scores five
passages of known relevance and fails if the ordering is wrong. If that check fails,
every re-ranking number from that machine is void.

**Ollama model tags move.** `gemma3:12b` is a tag, not a digest. The published numbers
came from digest `f4031aab637d`. Check with `ollama list`.

## Faster checks that do not need a full run

A full run is about ninety minutes. When only one thing changed, these answer in
minutes.

```bash
python -m scripts.check_counting   # the ten counting questions, about two minutes
python -m scripts.check_routing    # routing over all 55 questions, seconds
python -m scripts.check_reranker   # is the re-ranker ordering at all
python -m scripts.check_index --collection taskedin_full
```

## Without the real test sets

The harness runs end to end against synthetic fixtures, which confirms the machinery
before the real questions arrive.

```bash
make ingest-fixtures
python eval/run_eval.py --label "fixtures" \
    --testset eval/testset.fixtures.json --collection taskedin_test_fixtures
```

Those numbers mean nothing about quality. Eighteen invented questions against twenty
invented records measure that the pipeline works, not how well it answers.
