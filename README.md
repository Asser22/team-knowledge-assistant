# TaskedIn Internal Chatbot, proof of concept

Answers employee questions about company work, in Egyptian dialect, English, or a
mix of both, from real task and chat records. Two rules shape everything:

1. **Every employee sees only what they are already allowed to see.** If a person
   cannot open a task in TaskedIn today, the chatbot tells them nothing about it.
2. **Everything runs on our own servers.** No company data is sent to any outside
   service, and no model is trained on company data.

Built to a written design document (why each decision was made) and an
implementation plan (how to build it, phase by phase). Those two documents are not
in this repository; the section numbers referenced throughout the code and the docs
are theirs.

## How it works

A question takes one of two paths, chosen by a router:

- **Search path**, for questions whose answer is written in text, such as *what did
  we agree with this client*. The question is rewritten into dialect, formal
  Arabic, and English variants; the privacy filter and any date filter are applied;
  meaning based and keyword search run together and are fused; the candidates are
  re-ranked; the surrounding conversation is added; and the model writes an answer
  using only that content, citing the record behind each statement.
- **Counting path**, for questions whose answer is a number, such as *how many
  tasks did we close last quarter*. The question becomes a real SQL query, checked
  by our own code, scoped to the asking person's permitted rows, then executed. The
  number comes from counting records, never from the model estimating.

The privacy filter is applied by our code **before** the model is involved, in
both paths. It is never expressed as an instruction to the model.

## Layout

```
src/
  ingest/        reading, cleaning, splitting, labelling, indexing
  search/        embedding, hybrid retrieval, re-ranking, date parsing
  permissions/   the privacy filter, defined once, used by both paths
  sql/           the counting path with its safety controls
  generate/      prompts, answer generation, groundedness verification
  router/        decides which path a question takes
  api/           the HTTP interface
  logging/       per request audit log
  pipeline.py    the single end to end path, used by the API and the evaluation
eval/            test set, metrics, evaluation runner, run comparison
tests/           unit, integration, privacy, and safety tests with fixtures
scripts/         setup checks, model downloads, Phase 0 exploration
docs/            results log, phase checklist, notes
data/            real data, never committed
```

Two structural rules from the plan:

- `src/permissions/filter.py` is the only place the filter is defined. A test
  enforces this.
- `eval/results/` keeps every run. Results are never overwritten, because
  comparison over time is the point.

## Getting started

**Python 3.11 or later is required** — the code uses `datetime.UTC`, which does not
exist before it. On a Mac, `python3` is often still 3.9, and the failure is an
`ImportError` on an unrelated-looking line rather than anything about the version.

```bash
python3 --version               # 3.11 or later; 3.13 is what this was built against
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

docker compose up -d          # Qdrant on 6333
ollama pull gemma3:12b        # the language model
python -m scripts.download_models   # BGE-M3 and the re-ranker

python -m scripts.check_setup # verifies the section 4.4 gate
make test                     # unit, privacy, and safety tests
```

`docs/05-setup.md` has the full walkthrough, including what to do when Docker Desktop
is not installed.

## Current state

Measured 18 August 2026 on **all 165,838 live task groups**, with the model the design
specifies. **Every target is met.**

| Measure | Full corpus | Target | Met |
| --- | --- | --- | --- |
| Context recall | **0.94** | 0.80 | **yes** |
| Groundedness | **0.90** | 0.90 | **yes** |
| Answer correctness | **0.95** | 0.80 | **yes** |
| Counting accuracy | **0.90** | 0.85 | **yes** |
| Privacy pass rate | **1.00** | 1.00 | **yes** |
| Routing accuracy | **1.00** | – | – |

On the 6,668 group working slice the same configuration reaches recall 0.99 and
correctness 0.96. Two experiment queues, 34 steps, no failures; every retrieval
technique measured on its own, and every fix measured separately from the others.

Three things belong beside those numbers whenever they are quoted:

- **The same corpus with the pre-fix configuration missed two targets** — recall 0.79,
  groundedness 0.85. The fixes are what carry it at scale.
- **Correctness and groundedness are judged by a model**, checked against a person at
  9 of 9 on 17 August. Nine answers is a small sample and they were straightforward
  ones. `docs/09-judge-check.md`.
- **The test set was written by the person who built the system.** Every counting
  answer re-derives from the database and every privacy question was confirmed by
  query, but that is still the weakest part of any evaluation.

`docs/01-status.md` is the full picture: what is proven, what is assumed, every
deviation from the plan and why. To see it work:

```bash
make demo
```

That runs a dialect question, a mixed-language question, a time period question, a
question the data cannot answer, and then the same question asked by two different
people. The last one is the point: the person who owns the work gets the answer,
and the person without access gets nothing of it at all, because the content was
removed before any model saw it.

## Commands

See the `Makefile`, or `docs/06-commands.md` for the full list.

```bash
make check             # verify the environment gate from section 4.4
make test              # everything that does not need the models
make test-all          # including integration tests
make demo              # end to end demonstration
make ingest-fixtures   # load the synthetic fixtures into Qdrant
make serve             # run the API on 8000
make lint
```

## Documentation, in reading order

The files in `docs/` are numbered in the order they are meant to be read. Read them
top to bottom and the system arrives in the order it was built: what it is, how it
works, what data it works on, how it is configured, how to run it, what it measures,
and what is left.

**The first four are the ones that make the system make sense.** About two hours.
Everything after 09 is reference — read it when you need it.

| | File | What it is for | Time |
| --- | --- | --- | --- |
| **00** | **[the report](docs/00-report.md)** | **Read this one if you read nothing else.** What the system does, every experiment and what it settled, what worked and what did not and why, the three defects no metric found, and why this should be trusted in production | 25 min |
| 01 | [status](docs/01-status.md) | **Start here.** Where the project actually stands: what is proven on real data, what is assumed, every deviation from the plan and why | 30 min |
| 02 | [how it works](docs/02-how-it-works.md) | The system itself. What happens to a question, what happens to a record, where the privacy boundary sits, and which file to open for what | 30 min |
| 03 | [the data](docs/03-phase0-data-summary.md) | What the sample actually contains, every figure verified against the dump. The schema was not what the design assumed, and that shaped everything downstream | 25 min |
| 04 | [configuration](docs/04-configuration-explained.md) | Every setting in `config.yaml`, what it does, and what happens when you change it | 20 min |
| 05 | [setup](docs/05-setup.md) | Getting a machine from nothing to a passing environment gate | as needed |
| 06 | [commands](docs/06-commands.md) | Every command, by phase | reference |
| 07 | [the demonstration](docs/07-poc-demo.md) | How to run and present the POC demo | 15 min |
| 08 | [results log](docs/08-results-log.md) | Every measurement from the first baseline onwards, what changed between runs, and what surprised us. Ground rule 3 | 25 min |
| 09 | [the judge check](docs/09-judge-check.md) | Why two of the five numbers carry a caveat, and how far the judge can be trusted | 10 min |
| 10 | [phase checklist](docs/10-phase-checklist.md) | Every phase gate from the plan and its current state | reference |
| 11 | [what is left](docs/11-plan-to-ready.md) | The remaining work, each item costed in hours, and what is blocked on whom | 20 min |
| 12 | [operations](docs/12-operations.md) | Scheduled updates, backups, monitoring, log retention, and the security controls still needed before real employees use it | 15 min |
| 13 | [troubleshooting](docs/13-troubleshooting.md) | Every symptom mapped to the file or switch that owns it | reference |
| 14 | [results summary](docs/14-results-summary.md) | The Phase 10 one-page summary: every metric against its target, by category, with the limits stated. **Generated** by `make summarise` (or `bash scripts/build_summary.sh`), not written by hand — so edit the results log, not this page. Two spots are marked for a human to fill in | 5 min |

If you only have twenty minutes before meeting somebody about this, read 01, then
the results table in 08.

`docs/local/` holds notes tied to one particular machine — moving the project
between them, and the overnight experiment queue. They are excluded from source
control because they are operational notes about a laptop and a Mac mini rather than
anything about the system, and a reader would spend time on them for nothing.

## Handling data

Sample data is provided under a signed non disclosure agreement. Keep it inside
`data/`, which is excluded from source control. Never upload it to any external
service, and never paste it into any online tool. This applies to logs too: they
contain company content and are written to `data/logs/`.

**`eval/testset.json` is excluded for the same reason.** The 55 questions and their
verified answers are written directly from real task records and quote them, so the
file is company data wearing a test set's clothes. It lives on the machine and is
never committed. Two committed files stand in for it:

| File | What it is | Questions |
| --- | --- | --- |
| `eval/testset.example.json` | The shape, with invented content. Shows what an entry has to contain | 8 |
| `eval/testset.fixtures.json` | Runs the whole evaluation harness end to end against the synthetic fixtures, so anyone can exercise it with no access to company data | 18 |

Neither meets the Phase 1 gate, and neither is meant to: that gate requires 50 or
more questions whose answers were read out of real records, which is exactly the part
that cannot be committed. `python eval/validate_testset.py <file>` will say so, and
that is the check working rather than failing.

What *is* in the repository is the whole method: the gate criteria and the script
that enforces them, `scripts/build_testset_skeleton.py` to generate a fresh skeleton
from a database, and the harness that consumes any of them. Point it at a real
database and it produces a real test set.
