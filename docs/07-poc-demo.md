# The proof of concept demonstration

How to run it, what it proves, and what it does not. Written 16 August 2026 on the
laptop, updated 17 August on the Mac mini, on the real TaskedIn data from
`scriptAI.sql`.

Everything here runs on one machine with no network access to anything. That is the
first claim the demonstration makes and the easiest one to check: unplug it.

> **Run it once before you present it.** Its questions and its identity selection
> were both changed after the last time it ran, and they have not been exercised on
> the mini. If a curated question no longer lands on that person's records, the demo
> shows an empty result and looks like a broken system rather than a working one.
> Ten minutes, and it is the cheapest insurance in this project.

## Before you start

Three services, in this order. `scripts/check_services.py` verifies all three and
tells you what is missing, so run that rather than guessing.

```bash
colima start                                    # the VM Qdrant runs in
docker compose up -d                            # Qdrant on 6333
ollama serve                                    # the language models
source .venv/bin/activate
python -m scripts.check_services
```

The data must be loaded and indexed once:

```bash
python -m scripts.load_sqlserver_dump           # scriptAI.sql -> data/taskedin.db
python -m src.ingest.run --taskedin-db data/taskedin.db \
    --limit 400 --collection taskedin_poc --full-rebuild
```

Ingesting 400 task groups produces 417 content pieces and takes well under a minute
on the mini; the 6,700 group index the measurements use takes 8 minutes, at a measured
13.6 groups a second. The whole database is 172,062 task groups; see "What is a slice
and what is not" below for why the demonstration uses part of it.

## Running it

```bash
python -m scripts.demo_poc                  # retrieval, privacy, counting  (~10s)
python -m scripts.demo_poc --with-answers   # also the written answers      (~2min)
```

Run it once before the meeting. The models load from disk on first use and that
first run is much slower than the second.

## What each section shows

**1. Egyptian dialect and mixed language.** Two questions, one in Arabic and one
mixing Arabic and English in a single sentence, both returning the right records.
This is the retrieval claim: people ask in the language they work in, and the
system does not require them to translate themselves into English first.

**2. Counting.** The same question asked by three identities returns three
different numbers, each one correct for that person. The numbers come from a SQL
query executed against the database, printed alongside the answer. The model
writes the query; it never writes the number. A model asked to estimate a count
will produce a plausible one, and a plausible wrong number is worse than no number.

**3. The privacy demonstration.** This is the section that matters. The same
question is asked by two people and returns different records, with nothing in
common. Nothing about the question changed — only who asked. The filtering happens
in our code before the model is invoked, so the content one person may not see is
never in the model's input at all, and no phrasing of the question can talk it out.

Every retrieved record in every section is checked back against the database
independently, by a query written separately from the one the system uses. The line
`independently checked against the database` is that check. If it ever prints
`LEAKED`, the demonstration has failed and should be stopped.

**4. A question the records cannot answer.** Search always returns its nearest
neighbours — that is what a nearest-neighbour index does, and an empty result would
mean something was broken. The honesty comes from the answering step, which is
required to say when the records do not support an answer. Worth showing precisely
because it is the failure mode people rightly worry about.

## What runs differently on this laptop, and why

Both differences are printed on screen when the demonstration starts. Neither is
hidden, and neither is a property of the design.

**The re-ranker is off by default.** Not because it is slow to compute: warm, it
ranks a candidate set in well under a second. The embedding model and the re-ranker
are about 2.2GB each, and on an 8GB machine they cannot both stay in memory, so
every call evicts the other and pages it back from swap. That turns a 0.1s
retrieval into 30-55 seconds. Pass `--rerank` to include it and watch the clock.
The design document specifies a 24-48GB GPU server, where both stay resident.

**On the mini, use the configured `gemma3:12b`.** It runs entirely on the GPU there
and answers in seconds, so the `--model gemma3:4b` override the laptop needed is no
longer necessary and should not be used: it makes the answers visibly plainer than
the system's real output for no gain. On an 8GB machine the override is still
required, because the 12B model needs over ten minutes per answer.

This matters for how the demonstration should be read. On the mini, retrieval,
privacy *and* wording are all being shown at close to their real quality. On the
laptop, wording was not — it is the part most sensitive to model size. Whichever
machine you are on, the demonstration prints what it overrode, and any final
judgement about answer quality belongs to the evaluation on the server hardware
described in section 16 of the design document.

For the same reason, the demonstration retrieves for all questions first and only
then generates. Interleaving them makes each step page the other out of memory.

## What is a slice and what is not

| Shown | Real |
| --- | --- |
| 400 task groups in the demonstration, 6,668 in the larger index | 165,838 live task groups (172,062 including deleted) |
| Task titles, descriptions, state reasons, checklist items | The same, plus Firebase chat |
| Two identities | ~1,900 users |

Ingestion runs at a measured 13.6 task groups a second on the mini, so the full set is
roughly a four hour run. It is batched, so memory stays flat and the run can be
stopped and resumed rather than having to finish in one sitting. Nothing about it is
untested — it is time, not capability.

**The indexed slice is the oldest data, and it is not typical.** Ingestion orders by
start date, so what has been indexed is 2019 to 2021. Descriptions in those years are
plain text. From 2024 onwards most descriptions are HTML pasted out of a rich text
editor, and two thirds of the corpus sits in those later years. The cleaner handles
that markup and there are tests for it, but the numbers below were measured on the
part of the corpus least like the rest. If somebody asks which slice to measure next,
the answer is a recent one, not a bigger old one.

The 400 are the oldest by start date, so they are a consistent slice rather than a
hand-picked one. Nothing was selected for making the system look good, and the
questions in the demonstration were written against whatever those 400 contain.

**Chat is not in this demonstration.** The SQL dump contains task records only. The
Firebase chat export has not arrived. What stands in for conversation is task
commentary: state reasons saying why work moved state, and checklist items. Both
are labelled in the text as what they are, and both are cited as `task_db:` rather
than `firebase_chat:`, so nothing is presented as something a person said in a
conversation. When the chat export arrives it is a new source through the same
door, not a change to the pipeline.

## Questions worth expecting

**"Can it be wrong?"** Yes, and the interesting question is how it fails. It cites
every claim, so a wrong answer can be traced to the record it came from in one
click. It is required to say when the records do not cover the question. What it
cannot do is show somebody a record they are not entitled to, because that is
enforced before the model is involved rather than by asking the model nicely.

**"What about the 12B model / the GPU?"** See above. Retrieval and privacy are real
here; answer wording is not, and needs the server.

**"How current is it?"** Ingestion is incremental after the first run, so updating
processes only what changed. The demonstration uses a fixed slice, so it is a
snapshot, not live.

**"Are reporters meant to see the tasks they report on?"** Genuinely open, and it
needs a decision rather than a guess. Reporters are currently excluded, because
showing somebody less than they are entitled to is an annoyance and showing them
more is a disclosure. `--include-reporters` turns it on. This is question 1 in
`docs/03-phase0-data-summary.md`, along with five others the data cannot settle.

## The data does not leave the machine

Required by the non-disclosure agreement covering the sample, and true of the
design regardless. Every model runs locally through Ollama. Nothing is sent to any
hosted API. `data/` is excluded from version control and the pre-commit hook fails
the commit if anything under it is staged.

The same rule applies to the demonstration output, which contains real task titles
in Arabic: it is company content. Do not paste a transcript of a run into any
online tool, ticket, chat, or document that leaves the environment.
