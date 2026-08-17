# Status

Updated 17 August 2026, on the Mac mini, with the overnight queue still running.

This file has now been overtaken twice. The first version was written before the
real data arrived, and its central caveat — that every field name was a guess — died
with the dump. The second was written on an 8GB laptop, and its central caveat — that
every number came from a model four times smaller than the design specifies, with
two of the six retrieval techniques switched off — died with the move to the mini.

**Where it stands: four of the five targets are met on real data, on the specified
model, and privacy is 1.00 across every run ever taken.** The one target missed is
counting accuracy, and the cause is understood and written down in section
"Counting" below.

For running the demonstration, see `docs/07-poc-demo.md`. For what the data actually
contains, `docs/03-phase0-data-summary.md`.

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
- **Ingestion handles the real volume.** 6,700 task groups produce 7,471 content
  pieces in 8 minutes on the mini, a measured 13.6 groups per second. Re-running does
  not duplicate.
- **489 tests pass**: 455 without services, 34 against real Qdrant and the real
  models.

## The test set

The test set holds 55 questions written against the real records and passing every
Phase 1 gate criterion. It is **not in this repository** — its questions and answers
quote real task records, so `eval/testset.json` is ignored for the same reason
`data/` is. `eval/testset.fixtures.json` is committed in its place and exercises the
whole harness against the synthetic fixtures.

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

17 August 2026, on the Mac mini. 55 questions against 6,668 task groups, generating
and judging with `gemma3:12b` — the model the design specifies, running entirely on
the GPU, 28 minutes for the whole run.

| Measure | Result | With re-ranking | Target | Met |
| --- | --- | --- | --- | --- |
| Privacy pass rate | **1.00** | **1.00** | 1.00 | **yes** |
| Context recall | 0.91 | **0.95** | 0.80 | **yes** |
| Groundedness | 0.90 | **0.93** | 0.90 | **yes** |
| Answer correctness | 0.85 | 0.84 | 0.80 | **yes** |
| Counting accuracy | 0.60 | 0.60 | 0.85 | no |
| Routing accuracy | 0.95 | 0.95 | – | – |

The laptop's figures, for the size of the move: recall 0.75, groundedness 0.83,
correctness 0.55, counting 0.70. Nothing about the system changed between them. The
model did, and re-ranking became measurable at all.

**Privacy is the one that had to pass, and it has passed in every run ever taken.**
Five questions, each asked by somebody with no access to the records named, each
returning none of them. It is also the only number here that does not depend on
which language model was loaded, because it is decided by what retrieval returned
rather than by what a model said about it.

Two things must be said beside these numbers every time they are quoted:

1. **The corpus is 6,668 of 165,838 task groups**, and they are the oldest ones —
   2019 to 2021, the only years with no HTML markup. See the section on shape below.
   Retrieval quality at full volume is being measured now and is expected to fall.
2. **Correctness and groundedness come from a model judging a model — and that judge
   has now been checked and passes.** 9 of 9 agreement with the 12B judge on
   17 August, against 6 of 10 with the 4B one, where every disagreement had been the
   judge being too generous. So 0.85 and 0.90 can be quoted without the caveat that
   sat beside them until today. `docs/09-judge-check.md` has the working, including
   the two real defects the judge caught. Nine answers is a small sample and it checks
   the judge against one run; repeat it on whichever run you end up quoting.

### Counting is the one target missed, and all four failures are the same mistake

Every expected number in the test set was re-derived from the database on 17 August;
all ten verification queries agree, so the test set is sound. Four counting questions
fail, and three fail identically: the model adds `AssigneeId = :permitted_user_id`
to a query that the permission scope already covers.

The scope our code applies is creator **or** assignee. Adding an assignee condition
on top narrows it, so every wrong count is **too small** — the safe direction, and it
has no privacy consequence. But it is a wrong number presented confidently, which is
worse than a refusal, and it is the reason this target is missed.

**Fixed, and the model was not disobeying.** The prompt told it to write
`:permitted_user_id` "when the question is specifically about the person asking, such
as tasks I created" — and "how many tasks have I completed" *is* specifically about
the person asking. The rule was ambiguous and the model resolved it consistently the
wrong way. It now separates naming a **role** from speaking in the first person.

Because a prompt change cannot be verified except by measurement,
`src/sql/identity_filter.py` also removes such a restriction deterministically, with
fifteen tests. It runs before the safety check and before scoping, which is what makes
it safe: it can only widen a query, and only within the permission scope, because the
scope is added afterwards by our code and never consults the model's query. A botched
removal produces malformed SQL that the safety check rejects — it cannot produce a
query returning rows the person may not see.

Verified against the real database with the queries the model actually produced:
155 → 7,890, 237 → 622, 135 → 225, and the one question that does name the assignee
role correctly left alone. **Nine of ten rather than six, above the target**, pending
the confirming run. Full working in `docs/08-results-log.md`.

### Answers came back in the wrong language 40% of the time

Found by reading the judge check output, not by any test. Measured across both
completed runs: **18 of 45 answers were in a different language from the question, and
every one was an Arabic question answered in English.** Never the reverse.

The distribution is the finding, not the rate:

| Category | Mismatched |
| --- | --- |
| privacy | **4 of 4** |
| unanswerable | **2 of 2** |
| time | **3 of 3** |
| search | 9 of 32 |

What the first three have in common is that the system has to report an absence — no
records you may see, no answer in the data, nothing in that month. **Whenever it
explains that something is missing, it reverts to English**, which is the language the
prompt rule explaining absences was written in. The privacy comparison is the
demonstration's whole point and it was answering Egyptian dialect in English on every
single question.

The prompt already carried the rule, third of six, phrased as something for the model
to infer from the question. Inferring was the part that failed, and it is not a hard
problem: `src/logging/audit.py` already detects the script by character ratio for the
request log. **Fixed:** the language is decided by our code and handed to the model as
rule one, naming the language outright and stating that it binds when reporting what
the records do not contain. Applied at both call sites, including the verification
pass, which rebuilds the same prompt and would otherwise have undone the fix on
exactly the answers it rewrites.

Measured separately as its own step, because it changes what every answer looks like
and can therefore move correctness and groundedness.

### The model router is on, and it should not be

The rules alone route 54 of 55 questions correctly and cost nothing. The rules plus
the model route 51 of 55 and cost 0.58 seconds a question. It is worse, not merely
more expensive, and the questions it breaks are two of the five time questions —
sent to the counting path, which is why time is the weakest category.

It was a `True` default in `src/pipeline.py` with no entry in `config.yaml`, so every
run before 17 August used it without anyone choosing to. **Fixed:** it is now
`routing.use_model`, defaulting to off, overridable per run like every other
technique.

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

**A recent test set now exists.** `eval/testset-recent.json` holds 26 questions written
against 2025 and 2026 records — the markup years — with two identities whose access is
disjoint by query: 4362, whose work is product and marketing in Egyptian dialect, and
11199, whose work is HR and KPI reporting in English. Every count is computed from the
database rather than typed, every privacy question was confirmed unreadable by the
asking identity, and every search question was confirmed readable. It does not meet the
Phase 1 gate and is not meant to: that gate needs 50 questions and this is a supplement
to the main set, aimed at one specific doubt. It is ignored by git for the same reason
the main set is.

Running it needs the full index, which queue one is building. The cleaner was
confirmed on these records while writing them: descriptions that arrive as HTML with
Arabic numeric character references come out as readable prose.

## Most of the corpus is the same handful of recurring tasks

165,838 live task groups share only 14,394 distinct titles. 154,648 of them — 93% —
have a title that appears more than once, and 132,095 have a title that appears at
least fifty times.

| Kind of task, translated and generalised | Times it appears |
| --- | --- |
| A routine document-signing step | 7,321 |
| Sending samples out | 5,925 |
| A recurring marketing action plan | 5,767 |
| A monthly headcount return for invoicing | 4,944 |
| "email", used as a whole task title | 4,892 |

The titles themselves are not reproduced here. They are real, and this file is
shared; the shape is the finding, not the wording.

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

## Re-ranking: measured properly at last, and it works

**Resolved 17 August 2026 on the Mac mini.** Read the section below it for what the
problem was; this is the answer.

The re-ranker passed both gates on the mini — sane with nothing else loaded, and
still sane with `gemma3:12b` resident, which is the load an evaluation actually
applies. So for the first time in this project a re-ranking result means something:

| Measure | Off | On | Change |
| --- | --- | --- | --- |
| Context recall | 0.91 | **0.95** | +0.04 |
| Groundedness | 0.90 | **0.93** | +0.03 |
| Time questions, recall | 0.40 | **0.60** | +0.20 |
| English search, recall | 0.88 | **1.00** | +0.12 |
| Answer correctness | 0.85 | 0.84 | −0.01 |
| Runtime, 55 questions | 28 min | 70 min | 2.5× |

**Keep it.** It does exactly what it was chosen to do: it fixes the category that was
worst, by rescuing time questions whose records were being retrieved and then ranked
away.

The −0.01 on correctness is two questions, and reading them says judge rather than
system. On one, both runs refused an unanswerable question correctly and in nearly
the same words; the judge scored one 1.0 and the other 0.0. On the other, the
re-ranking answer was strictly more complete and scored lower. This is the fourth
time the judge has misjudged a refusal, and it is why the judge check gates
everything: a movement of ±0.03 in correctness currently cannot be told apart from
judge noise.

The cost is real — 2.5× the runtime — and it is a question for the server sizing in
design section 16, not a reason to turn it off.

## The re-ranker was fine. The laptop was not. Every re-ranking result measured there was void

Kept because it explains why nothing about re-ranking was known until 17 August, and
because the failure mode is one to watch for again on any machine short of memory.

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

1. **Any measurement of re-ranking taken on the laptop is worthless**, including
   anything implied by earlier notes here. Redone on the mini; see the section above.
2. Under memory pressure the failure is silent, so it could degrade results without
   anybody noticing. There is no useful guard: the corrupt scores are not identical
   or obviously invalid, just wrong, so nothing in the numbers distinguishes them
   from a genuine ranking.

The lasting answer to point 2 is `scripts/check_reranker.py`, which scores five
passages of known relevance and fails if the ordering is wrong, if relevant and
irrelevant are barely separated, or if two runs disagree. It was written against the
corrupt scores above and rejects them. The overnight queue runs it twice — once idle,
once with the night's model resident — and refuses to record a re-ranking result if
the second one fails. **A component nobody called is not a working component**, and
this is the check that turns that into something a machine can enforce.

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

The design specifies a 24–48GB GPU server. Everything measured so far has been on one
of two smaller machines, and the difference between them is most of the difference
between the two sets of numbers in this file.

| | The laptop | **The Mac mini M4** | The design |
| --- | --- | --- | --- |
| Memory | 8GB | **16GB** | 24–48GB |
| `gemma3:12b` | over 10 min per answer, 68% on CPU | **fully on GPU, 28 min for 55 questions** | as specified |
| Re-ranking | silently wrong under load; unmeasurable | **passes both gates, measured** | as specified |
| Which model ran | `gemma3:4b` | **`gemma3:12b`, the configured one** | as specified |

So the mini removed the caveat that mattered most. What it does not remove:

- **The corpus.** Every measurement so far is on 6,668 of 165,838 groups. The full
  ingestion is step 16 of the queue and is running.
- **Phase 8, the model comparison.** Two full runs against an Arabic-first model
  (Fanar-1-9B), which the laptop could not attempt at all. It is step 15.
- **Any statement about latency for real users.** These are batch measurements on a
  desktop machine, not a served system under concurrent load.

`config.yaml` names the server's models and always has. Nothing about the design was
changed to fit either machine; only run-time overrides, and every run records what it
overrode.

### Both services now survive the shell that started them

Twice in one night, Qdrant stopped mid-run with nothing in its log, because the
session that spawned it went away — `nohup` ignores a hangup but does not survive the
process group being killed. `scripts/install_services.sh` hands both to launchd:
Qdrant with `KeepAlive`, so it comes back whenever it stops including at boot, and
the queue with `RunAtLoad` so an interrupted night resumes itself from
`logs/last-completed-step.txt`. The queue is deliberately **not** `KeepAlive`: a step
that fails for a real reason must not be restarted in a loop.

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
question 1 of six in `docs/03-phase0-data-summary.md` that need a decision from the
business rather than from the data.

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
  to search gives a less direct answer rather than a wrong number. **The model half
  of it is now measured and is worse than the rules alone** — see above.
- Counting narrows the scope on first-person questions, so some counts come back too
  small. Understood, not yet fixed — see above.
- `estimate_tokens` is word based, not a real tokeniser, so chunk sizes are
  approximate. On real data this barely matters: only 1.11 pieces are produced per
  task group and the longest of 3,000 descriptions is 292 tokens against a 600 limit.
  It will matter when chat arrives.
- Retrieval quality at full volume is being measured for the first time now, and is
  exactly the kind of thing that changes with scale. Expect recall to fall: 25× more
  content is 25× more chances to rank the right record second.
- No number here says anything about latency for concurrent real users.

## Next

In order, and the first two are hours rather than days.

1. **Finish the overnight queue** — query rewriting, hybrid off, parent expansion
   off, recency weighting, the Phase 8 model comparison, then full ingestion and a
   full-volume run. Each writes a row into `docs/08-results-log.md`.
2. **Re-run the judge check with the 12B judge.** It gates two of the five numbers
   and it needs a person, not a machine. `python eval/check_judge.py --results <file>`.
3. **Turn the model router off and re-measure.** The cheapest improvement available.
4. **Fix the counting scope.** The one missed target, cause understood.
5. **Get answers to the six questions in `docs/03-phase0-data-summary.md`**,
   especially whether reporters may read. These are business decisions; the data
   cannot settle them.
6. **Wire in the Firebase chat export when it arrives.** It is a new source through
   an existing door, not a pipeline change.

Items 3 and 4 are deliberately held until the queue finishes, so that every
experiment in it differs from the baseline in exactly one setting. That is ground
rule 2, and breaking it would cost more than the fixes are worth.

## Where things live

The files in `docs/` are numbered in reading order; the README has the full table
with what each is for. The four that matter most: `01-status.md` is this file,
`02-how-it-works.md` explains the system and is where to start if you have not read
the code, `03-phase0-data-summary.md` is what the data contains with every figure
verified, and `08-results-log.md` is the measurement record required by ground rule 3.

## The data does not leave the machine

Required by the non-disclosure agreement covering the sample. Every model runs
locally. `data/` is git-ignored and the pre-commit hook fails any commit that stages
anything under it. This applies to demonstration output too, which contains real
task titles: do not paste a transcript into anything that leaves the environment.
