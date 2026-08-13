# TaskedIn Internal Chatbot, proof of concept

Answers employee questions about company work, in Egyptian dialect, English, or a
mix of both, from real task and chat records. Two rules shape everything:

1. **Every employee sees only what they are already allowed to see.** If a person
   cannot open a task in TaskedIn today, the chatbot tells them nothing about it.
2. **Everything runs on our own servers.** No company data is sent to any outside
   service, and no model is trained on company data.

Built from `TaskedIn-Chatbot-Design.pdf` (why each decision was made) and
`TaskedIn-Chatbot-POC-Plan.pdf` (how to build it, phase by phase).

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

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

docker compose up -d          # Qdrant on 6333
ollama pull gemma3:12b        # the language model
python -m scripts.download_models   # BGE-M3 and the re-ranker

python -m scripts.check_setup # verifies the section 4.4 gate
make test                     # unit, privacy, and safety tests
```

`docs/setup.md` has the full walkthrough, including what to do when Docker Desktop
is not installed.

## Current state

The pipeline is complete and tested against synthetic fixtures, including against
the real embedding, re-ranking, and language models. It has never seen real data.
`docs/status.md` records exactly what is proven, what is only assumed, the three
deviations from the plan and why, and the first steps to take when the sample data
arrives.

To see it work:

```bash
make demo
```

That runs a dialect question, a mixed-language question, a time period question, a
question the data cannot answer, and then the same question asked by two different
people. The last one is the point: the person who owns the work gets the answer,
and the person without access gets nothing of it at all, because the content was
removed before any model saw it.

## Commands

See the `Makefile`, or `docs/commands.md` for the full list.

```bash
make check             # verify the environment gate from section 4.4
make test              # everything that does not need the models
make test-all          # including integration tests
make demo              # end to end demonstration
make ingest-fixtures   # load the synthetic fixtures into Qdrant
make serve             # run the API on 8000
make lint
```

## Documentation

| File | What it is for |
| --- | --- |
| [docs/how-it-works.md](docs/how-it-works.md) | **Start here to understand the system.** What happens to a question, what happens to a record, where the privacy boundary is, and which file to open for what. About half an hour. |
| [docs/status.md](docs/status.md) | What is proven, what is only assumed, and the numbered first steps when the data arrives |
| [docs/setup.md](docs/setup.md) | Full environment setup, including when Docker Desktop is missing |
| [docs/commands.md](docs/commands.md) | Every command, by phase |
| [docs/troubleshooting.md](docs/troubleshooting.md) | When a number is wrong or a service will not start, mapped to the file or switch that applies |
| [docs/operations.md](docs/operations.md) | Running it: scheduled updates, backups, monitoring, log retention, and the security controls still needed before real employees use it |
| [docs/results-log.md](docs/results-log.md) | Every measurement, from baseline onwards, and what surprised us |
| [docs/phase-checklist.md](docs/phase-checklist.md) | Every phase gate and its state |

## Handling data

Sample data is provided under a signed non disclosure agreement. Keep it inside
`data/`, which is excluded from source control. Never upload it to any external
service, and never paste it into any online tool. This applies to logs too: they
contain company content and are written to `data/logs/`.
