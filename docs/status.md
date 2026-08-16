# Status

Updated 16 August 2026, after the real data arrived. The previous version of this
file was written before it, and its central caveat — that every field name was a
guess — no longer applies. What replaced it is recorded below.

For running the demonstration, see `docs/poc-demo.md`. For what the data actually
contains, `docs/phase0-data-summary.md`.

## What changed when the data arrived

The sample came as `scriptAI.sql`, a 1.3GB UTF-16 SQL Server dump of the task
database. It did not match the shape the design document assumed, and correcting
for that was most of the work:

| Assumed | Actual |
| --- | --- |
| One task table | Two levels: `TaskGroups` holds the content, `Tasks` holds one row per assignment |
| `status` on the task | `TaskStateId` on each assignment, joined to `TaskStates`; a group's state is its most recent assignment's |
| A `client` column | None. `ProjectId` is set on 88 rows out of 172,062 |
| Rows are deleted | Soft deletes (`IsDeleted`) throughout, on every table |
| Creator and assignee | Also reporters, a third role the design does not mention |
| A creation date | `CreationDate` is unreliable; `StartDate` is the real one |
| Chat alongside tasks | No chat at all. The Firebase export has not arrived |

Everything downstream was moved onto the real schema: the permission filter, the
schema description given to the model, the ingestion source, the test fixtures, and
the whole test suite.

## What is proven on real data

- **Retrieval works on real Arabic and mixed-language content.** Questions in
  Egyptian dialect and questions mixing Arabic and English both return the right
  task groups out of the indexed slice.
- **The privacy filter holds.** Every retrieved piece in every demonstration run is
  checked back against the database by an independently written query. No leaks.
  The same question asked by two identities returns disjoint results.
- **Counting is scoped and exact.** The same counting question returns a different
  correct number per identity, from SQL executed against the database, with the
  permission condition verified present on the executed statement.
- **Ingestion handles the real volume.** 400 task groups produce 417 content pieces
  in 80 seconds to three minutes, depending on memory pressure. Re-running does not
  duplicate.
- 420 tests pass: 388 without services, 32 against real Qdrant and the real models.

## The test set

`eval/testset.json` holds 55 questions written against the real records and passing
every Phase 1 gate criterion:

| Category | Count | Share | Target |
| --- | --- | --- | --- |
| search, Arabic | 16 | 29% | 30% |
| search, English | 8 | 15% | 15% |
| search, mixed | 8 | 15% | 15% |
| counting | 10 | 18% | 15% |
| time | 5 | 9% | 10% |
| privacy | 5 | 9% | 10% |
| unanswerable | 3 | 5% | 5% |

Every search answer was verified by reading the record it comes from. Every counting
question carries a `verification_query` and a number computed from the database, so
the expected answer can be re-derived rather than trusted. Every privacy question
names the exact task groups that must not come back, and that those identities
cannot see them was confirmed by query, not assumed.

Two deliberate properties: several questions appear twice under different
identities, so a wrong answer that ignores permissions shows up as a difference; and
some questions have thin or absent answers in the records, because a system that
only ever meets answerable questions is not being tested.

Nothing in the demonstration should be read as a quality number. Measurement comes
from the harness and the numbers below.

## Measured, on real data

First real baseline, 16 August 2026. 55 questions against 6,668 task groups.

| Measure | Result | Target | Met |
| --- | --- | --- | --- |
| Privacy pass rate | **1.00** | 1.00 | **yes** |
| Context recall | 0.70 | 0.80 | no |
| Groundedness | 0.80 | 0.90 | no |
| Answer correctness | 0.50 | 0.80 | no |
| Counting accuracy | 0.62 | 0.85 | no |

**Privacy is the one that had to pass, and it did.** Five questions, each asked by
somebody with no access to the records named, each returning none of them. It is
also the only number here that does not depend on which language model was loaded,
because it is decided by what retrieval returned rather than by what a model said
about it.

Everything else is below target, and the run was not the configuration the design
specifies: a 4B model generating, a 4B model judging, re-ranking off, query
rewriting off, and the oldest and least representative 4% of the corpus. Three of
those depress the numbers and the fourth makes them noisier in both directions.
Read them as "the system works end to end and here is the first honest measurement",
not as a verdict on the design. `docs/results-log.md` has the per-category detail
and what to investigate first.

The two most useful things it found are not the scores. Two counting questions
crashed on a `[user_id]` placeholder the model invented; and every unanswerable
question was refused correctly and then scored wrong by the judge. Both are fixed
or under investigation, and neither would have been visible without running it.

## The data changed shape over time, and the oldest part is the least representative

Task descriptions were plain text until 2022. From 2024 they are mostly HTML pasted
out of a rich text editor, with the Arabic stored as numeric character references
and, in 3,772 cases, a stylesheet carried along with it.

| Year | Live task groups | With HTML markup |
| --- | --- | --- |
| 2019 | 4,058 | 0 |
| 2020 | 10,252 | 0 |
| 2021 | 28,412 | 0 |
| 2022 | 9,897 | 9 |
| 2023 | 3,381 | 657 |
| 2024 | 16,696 | 5,938 |
| 2025 | 57,682 | 34,302 |
| 2026 | 35,459 | 20,474 |

This matters more than it first appears. Ingestion orders by start date, so the
first 6,668 groups — everything indexed, demonstrated and measured so far — are from
2019 to 2021 and contain **no markup at all**. The part of the corpus the system has
been tested against is the part least like the rest of it, and two thirds of the
data is in the years where markup is the norm.

Two consequences, both now handled but neither yet measured at scale:

- The cleaner previously removed `<style>` tags while leaving the stylesheet body
  behind as prose, so rules like `p.p1 {margin: 0.0px; font: 14.0px 'Geeza Pro'}`
  were indexed as searchable content and would have been shown in citations as
  though somebody had written them. On one real description this was 300 of 698
  cleaned characters. Fixed, with tests.
- Arabic stored as `&#x62A;` entities decodes correctly, which was worth confirming
  rather than assuming.

The next measurement should be taken on a recent slice, not a larger old one.

## Most of the corpus is the same handful of recurring tasks

165,838 live task groups share only 14,394 distinct titles. 154,648 of them — 93% —
have a title that appears more than once, and 132,095 have a title that appears at
least fifty times.

| Title | Times it appears |
| --- | --- |
| اوراق التوقيع | 7,321 |
| إرسال التجارب | 5,925 |
| Media Buying Action Plan | 5,767 |
| حصر باعداد موظفين القسم لأصدار فواتير الشهر | 4,944 |
| ايميل | 4,892 |

These are recurring operational tasks: the same work raised again every day, week or
month. It is not a data quality problem, it is what the company's work looks like.
But it changes what good retrieval means, in a way the design document does not
anticipate:

- A question matching a recurring title has thousands of near-identical candidates.
  Returning the top five gets five arbitrary instances of the same task, which
  answers nothing. The five slots are spent before any other content is considered.
- "How many times did we do X" is a counting question, not a search one, and the
  router already sends it down the SQL path. That is the right answer for this shape
  of data and worth saying out loud.
- `recency_weight` exists in `config.yaml` and is currently 0.0. Phase 9 Step 3
  anticipated needing it once the full seven years were loaded; this is the reason
  it will be needed. For a recurring task, the recent instance is almost always the
  one being asked about.

Not yet measured, because the indexed slice is the oldest data and contains only 326
repeated titles. It should be measured on a recent slice before anyone tunes it.

## Retrieval was not repeatable, which made every measurement noisy

Found by checking, not by anything failing. The same question, asked five times with
everything else identical, returned a matching record in three runs and missed it in
two.

Not the embedding model: the same query embeds to a byte-identical vector every
time. Not the index: dense search alone and sparse search alone are each perfectly
repeatable. **It was the fusion.** Most documents are found by only one of the two
searches, so their reciprocal-rank scores are exactly equal, and the tie-break at
the top-k boundary chose different documents on different calls.

The two halves are now fetched separately and fused in `src/search/retrieve.py`,
where the tie-break is defined (by piece id — arbitrary but fixed) rather than
incidental. Verified stable across repeated runs, with tests covering the case where
every score ties.

This matters more than it sounds. An improvement of a few points cannot be told
apart from noise if the baseline moves on its own, and ground rule 1 is to measure
before and after every change. **The earlier 0.70 → 0.75 improvement was measured
under this noise and should be treated as approximate.**

Measured after the fix: **retrieval recall 0.919** across the 37 search and time
questions, against a target of 0.80. That is the retrieval layer alone. The
evaluation's `context_recall` of 0.75 is measured through the answer's citations, so
the gap between the two is content that was retrieved and then not cited — which is
worth investigating on its own.

## The re-ranker is fine. This machine is not. Every re-ranking result measured here is void

Measured 16 August 2026, and it changes how the earlier notes about re-ranking
should be read.

Asked to rank five passages against an Arabic query, with memory free, the
re-ranker is exact and stable across runs:

| Score | Passage |
| --- | --- |
| 0.6414 | the task record that exactly matches the query |
| 0.3447 | a related record on the same subject |
| 0.0000 | a state-change message |
| 0.0000 | an unrelated marketing task |
| 0.0000 | "The quick brown fox jumps over the lazy dog" |

The same call, with the API server and a language model also resident, produced
this instead — alongside a Metal `kIOGPUCommandBufferCallbackErrorOutOfMemory`:

| Score | Passage |
| --- | --- |
| 0.0519 | a related record |
| 0.0357 | a state-change message |
| 0.0061 | **the exact match** |
| 0.0052 | **"The quick brown fox jumps over the lazy dog"** |
| 0.0017 | an unrelated marketing task |

The ranking is essentially random, and the English filler outranks the exact Arabic
match. **No exception is raised.** The scores come back, they are wrong, and nothing
says so.

That explains a retrieval result that looked like a model failure: searching for a
real task with re-ranking on returned none of the three matching records, while the
same search with re-ranking off returned all three. It was not the re-ranker judging
badly. It was the GPU running out of memory and the computation being silently
abandoned.

Two consequences, and the first is the important one:

1. **Any measurement of re-ranking taken on this laptop is worthless**, including
   anything implied by earlier notes here. It has to be redone where the model fits.
2. Under memory pressure the failure is silent, so it could degrade results without
   anybody noticing. There is no useful guard: the corrupt scores are not identical
   or obviously invalid, just wrong, so nothing in the numbers distinguishes them
   from a genuine ranking.

## Three bugs found only by running against reality

Recorded because each passed code review and its own tests first.

1. **The loader silently dropped 40% of the content.** Multi-line `INSERT`
   statements were treated as one statement per line, so 68,384 of 172,062 task
   groups were skipped without error. Found by comparing loaded rows against the
   `INSERT` count in the dump, not by reading the loader.
2. **Every real timestamp was mangled.** A `.` to `-` replacement intended for
   `dd.mm.yyyy` broke `datetime2(7)` fractional seconds. The fix tries ISO parsing
   first. The tests passed because the fixtures used the format the code expected.
3. **Task commentary was cited as Firebase chat.** State reasons and checklist items
   read from the SQL database were labelled `firebase_chat:`, attributing content to
   an export we do not have and presenting a state change as something a person
   said. Now `task_db:`, pinned by tests in `tests/test_taskedin_source.py`.

A fourth, of the same kind: an answer that correctly refused to answer was scored
`full` coverage, because the model's actual phrasing was not in the marker list.
This is the second time that has happened. See the note under known limits.

## Running on this machine

The design specifies a 24-48GB GPU server. This is an 8GB laptop, and the gap shows
up as memory rather than compute:

- The embedding model and the re-ranker are ~2.2GB each and cannot both stay
  resident. Interleaving them turns a 0.1s retrieval into 30-55s of swapping. The
  demonstration therefore runs with re-ranking off by default and does all its
  retrieval before loading any generation model.
- `gemma3:12b`, the configured model, needs over ten minutes per answer here.
  `gemma3:4b` answers in 5-30 seconds and is what the demonstration uses, via the
  `model` override rather than a config change.

`config.yaml` still names the server's models. Nothing about the design was changed
to fit this machine; only the demonstration overrides, and it prints what it
overrode.

## Deviations from the plan, and why

**The re-ranker loads through sentence-transformers, not FlagEmbedding.**
Section 4.2 allows either. FlagEmbedding's `FlagReranker` calls a tokeniser method
that transformers 5 removed, so it fails to load. `sentence_transformers.CrossEncoder`
loads the same BAAI/bge-reranker-v2-m3 weights and ranks correctly. BGE-M3 itself
still uses FlagEmbedding, because it is what produces the dense and sparse
representations together.

**ragas is not installed.** Section 4.2 lists it for accuracy measurement. Its
current release cannot be imported alongside the installed langchain-community, and
it defaults to sending content to OpenAI for judging, which ground rule 5 forbids.
`eval/metrics.py` and `eval/judge.py` implement the metrics from section 17 against
a locally running judge, which is what Phase 3 Step 4 asks for anyway.

**Attachment handling is written but not wired in.** Section 20 asks whether
spreadsheet contents need answering from. The splitter exists and is tested, so the
answer is a config change rather than new work, but nothing calls it yet.

**Reporters are excluded from access.** The design names creators and assignees
only, and the data cannot settle whether reporters were meant to have read access.
Showing somebody less than they are entitled to is an annoyance; showing them more
is a disclosure. `--include-reporters` turns it on once someone decides. This is
question 1 of six in `docs/phase0-data-summary.md` that need answers from the CTO.

## Known limits

- Conversation history is in memory, so it is lost on restart.
- The coverage classification reads the answer text for phrases like "does not
  contain". It works because the prompt requires the model to state its gaps, but it
  is a heuristic and it has now been wrong twice, both times because a real phrasing
  was missing from the marker list. Every marker in `detect_coverage` now comes from
  output the model actually produced. Keep checking it against answers you read, and
  add new phrasings with a test.
- The router decides unambiguous counting questions in code and asks the model for
  the rest. Search is the fallback when the model is unavailable, because a misroute
  to search gives a less direct answer rather than a wrong number.
- `estimate_tokens` is word based, not a real tokeniser, so chunk sizes are
  approximate.
- The demonstration indexes 400 of 172,062 task groups. Retrieval quality at full
  volume is untested, and is exactly the kind of thing that changes with scale.

## Next

1. Write a real test set: questions in Egyptian dialect, English, and mixed, against
   the indexed slice, with answers verified by reading the records.
2. Run the evaluation and record a baseline in `docs/results-log.md`.
3. Get answers to the six questions in `docs/phase0-data-summary.md`, especially
   whether reporters may read.
4. Ingest at full volume and re-measure.
5. Wire in the Firebase chat export when it arrives. It is a new source through the
   existing door, not a pipeline change.

## Where things live

`docs/poc-demo.md` is how to run and present the demonstration.
`docs/phase0-data-summary.md` is what the data contains, with every figure verified.
`docs/how-it-works.md` explains the system and is the place to start if you have not
read the code. `docs/operations.md` lists the security and operational controls
still needed before real employees use this. `docs/phase-checklist.md` tracks every
phase gate. `docs/results-log.md` is the record required by ground rule 3.
`docs/commands.md` lists every command, and `docs/troubleshooting.md` maps each
symptom in section 18 of the plan to the file or switch that applies here.

## The data does not leave the machine

Required by the non-disclosure agreement covering the sample. Every model runs
locally. `data/` is git-ignored and the pre-commit hook fails any commit that stages
anything under it. This applies to demonstration output too, which contains real
task titles: do not paste a transcript into anything that leaves the environment.
