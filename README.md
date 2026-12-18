<img src="media/mark.svg" alt="" width="48">

# Team Knowledge Assistant
![Bilingual team search](media/cover.webp)

An on-premises research prototype for questions about team work in Egyptian Arabic and English. It can retrieve a discussion with citations or count tasks across the records an employee can access.

**Where to start:** [Architecture](docs/02-how-it-works.md) · [Synthetic fixture demo](scripts/demo.py) · [Setup](docs/05-setup.md) · [Evaluation](docs/14-reproducing-the-results.md)

## Check an export in under a minute

Use Python 3.11 or newer. This check runs locally with the same validation models used by the ingestion pipeline. It needs no API key, language model or database.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install pydantic==2.13.4
.venv/bin/python -m scripts.validate_export tests/fixtures/tasks.json --chat tests/fixtures/chat.json
```

For your own export, replace the paths with JSON arrays under `data/`. Omit `--chat` for tasks alone. The command checks record structure, duplicate IDs and links between messages and tasks. A successful check does not establish that employee permissions are correct.

## Run the fixture demo

Follow the [setup guide](docs/05-setup.md) for Python, Qdrant and the local models. From the repository root, run `make setup`, `make services`, then `make demo`. The demo loads fictional tasks and conversations and asks the same question as two different employees.

## Integrating another workspace

For exported records, start with [FileSource](src/ingest/extract.py). It reads JSON, CSV and Excel and accepts column mappings for both tasks and chat. The [task fixture](tests/fixtures/tasks.json) and [chat fixture](tests/fixtures/chat.json) show the record shape.

The existing ingestion adapter targets the original task system. To use a different one, map its task IDs, messages, timestamps, and user/group grants into the pipeline. Start with the synthetic fixtures and run `make test-privacy` before connecting company records. The original data, models and a hosted production instance are outside this distribution.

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
  api/           the HTTP interface, and the chat page it serves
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

**Python 3.11 or later is required**: the code uses `datetime.UTC`, which does not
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

## Evaluation on private task records

These historical results describe the original deployment. The public fixtures are for functional testing.

Measured 30 August 2026 on **all 165,838 live task groups**, with the model the design
specifies. **Every target is met on both test sets**: the one it was tuned on, and 26
held-out questions on later records with different identities that no decision in the
project was informed by.

| Measure | Tuning set | **Held-out** | Target |
| --- | --- | --- | --- |
| Context recall | **0.96** | **0.83** | 0.80 |
| Groundedness | **0.94** | **0.95** | 0.90 |
| Answer correctness | **0.85** | **0.81** | 0.80 |
| Counting accuracy | **1.00** | **1.00** | 0.85 |
| Privacy pass rate | **1.00** | **1.00** | 1.00 |

The same corpus with the pre-fix configuration scores recall 0.79, groundedness 0.85
and counting 0.60, missing three targets. Four experiment queues, 44 steps, no
failures: every retrieval technique measured on its own, every fix measured separately,
then the chosen configuration run against questions it had never seen.

**Scope: task records only.** Chat and voice are out of scope for the POC, so nothing
here waits on the Firebase export.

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

<details>
<summary>Full command reference, chat interface and data handling</summary>

## Commands

See the `Makefile`, or `docs/06-commands.md` for the full list.

```bash
make check             # verify the environment gate from section 4.4
make test              # everything that does not need the models
make test-all          # including integration tests
make demo              # end to end demonstration
make ingest-fixtures   # load the synthetic fixtures into Qdrant
make serve             # run the API on 8000
make web               # the same API with the chat page, on 8000
make lint
```

## The chat page

```bash
make web        # then open http://localhost:8000
```

One HTML file, served by the API itself, with no build step and no framework. It calls
`POST /ask/stream`, which answers exactly as `POST /ask` does and additionally sends
each stage as it starts: reading the question, deciding how to answer it, writing the
query, correcting it, checking it, running it. A question that needs a number takes
about forty seconds on this hardware, almost all of it the model writing one statement,
and a progress bar that is not tied to the work would be a guess. These stages are
emitted by the code that is about to do them.

Counting answers carry a `headline` field beside `answer`: the same figure said as a
sentence, composed from the criteria the counting path produced rather than from the
question. `answer` is unchanged, because the command line and both evaluation suites
read the figure from its first line.

Every identity in the data is offered, ordered so the ones who answer every kind of
question with a real figure come first: ranking by volume alone puts somebody with no
task groups of their own at the top, whose honest answer to "how many tasks did I
create" is zero and reads as a broken system. Each one is labelled only by its employee
number, never by a name, because a name would claim an identity the data does not carry.
`?as=<number>` in the address pins a window to one identity on load, so several windows
can run side by side without the picker, which clears the conversation, ever being
touched. `python -m eval.demo_users` asks the top few the demonstration questions and
checks every figure against hand-written SQL.

A follow-up is answered against the question before it. "How many tasks are assigned to
me" then "and how many of those are completed" counts the completed work among the
assigned, not among everything visible, and the criteria line says which. A question
that points back with nothing to point at is refused rather than answered, because
counting everything is wrong in the direction that reads as correct.

Under each answer is what the system did to reach it: what was counted, in words, and
the query that ran, after scoping. It is collapsed by default and it is the point of
the page, not a debugging aid. A number nobody can check is a number nobody should use.

## Documentation, in reading order

The files in `docs/` are numbered in the order they are meant to be read. Read them
top to bottom and the system arrives in the order it was built: what it is, how it
works, what data it works on, how it is configured, how to run it, what it measures,
and what is left.

**The first four are the ones that make the system make sense.** About two hours.
Everything after 09 is reference, read it when you need it.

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
| 09 | [the judge check](docs/09-judge-check.md) | Two of the five numbers come from a model judging a model. This is the check of that judge against a person, and how far it can be carried | 10 min |
| 10 | [phase checklist](docs/10-phase-checklist.md) | Every phase gate from the plan and its current state | reference |
| 11 | [operations](docs/11-operations.md) | Scheduled updates, backups, monitoring, log retention, and the security controls still needed before real employees use it | 15 min |
| 12 | [troubleshooting](docs/12-troubleshooting.md) | Every symptom mapped to the file or switch that owns it | reference |
| 13 | [results summary](docs/13-results-summary.md) | The Phase 10 one-page summary: every metric against its target, by category, with the limits stated. **Generated** by `make summarise` (or `bash scripts/build_summary.sh`), not written by hand, so edit the results log, not this page. Two spots are marked for a human to fill in | 5 min |
| **14** | **[reproducing the results](docs/14-reproducing-the-results.md)** | **Read this to re-run any published number.** What you need that is not in this repository, the exact commands, and which measures should reproduce exactly against which will vary and by how much | 10 min |
| **15** | **[what went wrong, and what changed](docs/15-demo-failures-and-fixes.md)** | **Read this after 00.** Eight faults found by demonstrating the system rather than by measuring it: counts that contradicted each other, a query cancelled without saying so, an incremental update that skipped three quarters of all changes. What caused each, what changed, and how to check it | 20 min |

For the short version: 00 states the result and the reasoning behind it; 08 has every
measurement it rests on.

`docs/local/` holds notes tied to one particular machine, moving the project
between them, the overnight experiment queue, and working copies of the demonstration
notes that name real identifiers. They are excluded from source control because they
are operational notes about particular hardware and a particular extract rather than
anything about the system.

Five tools are worth knowing about before reading any of the above, because most
questions about a number are answered faster by running one than by reading:

    python -m scripts.ask                       ask it anything, as anybody
    python -m scripts.db check "<question>"     the query behind an answer, and how to rerun it

    python -m eval.counting_precision           is a count right, and right for the right reason
    python -m eval.consistency                  do the answers agree with each other
    python -m eval.regression --first <id> --second <id>
                                                is anything that was once wrong wrong again
    python -m eval.demo_users                   every identity the interface offers, against
                                                queries written by hand

The last four take no test set: they check the system against the database and against
itself. Run them after loading, after rebuilding the index, and before showing this to
anybody. `docs/14-reproducing-the-results.md` says what each measures and why the three
are different questions.

## What is not in this repository

Sample data is covered by a signed non-disclosure agreement, so the boundary is drawn
in the file tree rather than in a warning somebody has to remember.

| Excluded | Why |
| --- | --- |
| `data/` | The SQL dump, the database, request logs, demonstration output |
| `eval/testset.json`, `eval/testset-recent.json` | The two real test sets. Their questions and verified answers quote real task records |
| `eval/results/*.json` | Every run's stored answers |
| `qdrant_storage/` | The built index is the data in another shape |
| `docs/local/` | Notes tied to one machine |
| `*.pdf` | The design document and implementation plan |

**Every Arabic string in this repository is invented.** The fixtures, the worked
examples and the test questions were written to exercise dialect, mixed script and
Arabic date handling; none is a real task record. Identity numbers and record ids in
tests and documentation are synthetic. Verify with:

```bash
git ls-files | xargs grep -l $'[\u0600-\u06ff]'
```

What remains committed is the whole method: the Phase 1 gate criteria and the script
enforcing them, a skeleton generator that builds a test set from a database,
`eval/testset.example.json` for the shape, and `eval/testset.fixtures.json`, which runs
the entire evaluation harness against synthetic fixtures. Neither committed set meets
the Phase 1 gate, and neither is meant to: that gate needs answers read out of real
records, which is exactly the part that cannot be shared. Point the harness at a real
database and it produces a real test set.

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

</details>
