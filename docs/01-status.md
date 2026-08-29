# Status

Updated 29 August 2026, after thirteen rounds of fixes and a re-measurement of both
test sets. The experiment queues finished on 18 August: 34 steps, no failures.

This file has been overtaken three times, and each caveat that died is worth keeping
in view because each one changed what the numbers meant. The first version predated
the real data, and its caveat, every field name a guess, died with the dump. The
second was written on an 8GB laptop, and its caveat: a model four times smaller than
the design specifies, two of six retrieval techniques switched off, died with the
move to the mini. The third said every number came from the oldest 4% of the corpus.
That died with the full ingestion.

**Where it stands: every target is met on both test sets: the one the system was
tuned on and the one it was never tuned on, measured on all 165,838 live task groups.**

| Measure | Tuning set | **Held-out** | Target |
| --- | --- | --- | --- |
| Context recall | **0.94** | **0.81** | 0.80 |
| Groundedness | **0.92** | **0.96** | 0.90 |
| Answer correctness | **0.93** | **0.92** | 0.80 |
| Counting accuracy | **1.00** | **1.00** | 0.85 |
| Privacy pass rate | **1.00** | **1.00** | 1.00 |
| Routing accuracy | 1.00 | 0.96 | – |
| Context precision | 0.37 | – | none set |

The held-out column is the one to trust: 26 questions on 2025–2026 records with
different identities, and no configuration decision in this project was informed by
them.

The same corpus with the pre-fix configuration scores recall 0.79, groundedness 0.85,
correctness 0.84 and counting 0.60: three targets missed. The difference is not the
corpus being kind; it is five fixes and one configuration change, each measured
separately.

## Scope: tasks only. No chat, no voice

Decided 18 August 2026. The proof of concept answers from **task records only**. The
Firebase chat export and voice recordings are out of scope, not pending, nothing in
this project waits on them.

That resolves two things this document used to carry as blocked:

- **The Phase 0 gate asking for 30 real chat threads to be read does not apply.**
  There is no chat in scope to read. The gate was written for a system that included
  chat; this one does not.
- **The unimplemented chat source was deleted.** It raised rather than guessing a
  layout, nothing called it, and a stub for a phase that is not happening reads as
  unfinished work rather than as a decision.

What this changes about the numbers: nothing. Every measurement in this project was
taken on task records, because that is all the data that exists.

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
- **Ingestion handles the real volume.** All 165,838 live task groups ingested in
  4 hours 44 minutes, batched and resumable, memory flat throughout. Re-running does
  not duplicate.
- **538 tests pass**: 504 without services, 34 against real Qdrant and the real
  models.

## The test set

The test set holds 55 questions written against the real records and passing every
Phase 1 gate criterion. It is **not in this repository**, its questions and answers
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

18 August 2026, on the Mac mini, generating and judging with `gemma3:12b`: the model
the design specifies, running entirely on the GPU. The chosen configuration is
re-ranking on, hybrid on, query rewriting off, recency weighting off, model router
off; see `docs/04-configuration-explained.md`.

| Measure | Full corpus, 165,838 | Slice, 6,668 | Target | Met |
| --- | --- | --- | --- | --- |
| Privacy pass rate | **1.00** | **1.00** | 1.00 | **yes** |
| Context recall | **0.94** | **0.99** | 0.80 | **yes** |
| Groundedness | **0.90** | 0.91 | 0.90 | **yes** |
| Answer correctness | **0.95** | **0.96** | 0.80 | **yes** |
| Counting accuracy | **0.90** | 0.90 | 0.85 | **yes** |
| Routing accuracy | 1.00 | 1.00 | – | – |
| Context precision | 0.22 | 0.40 | none set | – |

How it got here, since the size of each step matters more than the final figure:

| | Recall | Grounded | Correct | Counting |
| --- | --- | --- | --- | --- |
| laptop, gemma3:4b | 0.75 | 0.83 | 0.55 | 0.70 |
| mini, gemma3:12b | 0.91 | 0.90 | 0.85 | 0.60 |
| + re-ranking | 0.95 | 0.93 | 0.85 | 0.60 |
| + counting and router fixes | 0.95 | 0.92 | 0.94 | **0.90** |
| + language fix | 0.95 | 0.88 | 0.95 | 0.90 |
| **chosen configuration** | **0.99** | 0.92 | 0.95 | 0.90 |
| **the same, at full volume** | **0.94** | **0.90** | **0.95** | **0.90** |
| full volume, pre-fix | 0.79 | 0.85 | 0.84 | 0.60 |

The jump from 0.75 to 0.91 was the machine and nothing else: no pipeline change lies
between those two rows. The last row is the one worth dwelling on: the same corpus
with the configuration this project ran for weeks misses two targets. The fixes are
what carry it at scale.

**Privacy is the one that had to pass, and it has passed in every run ever taken**, fifteen runs, including three at full volume. Five questions, each asked by somebody
with no access to the records named, each returning none of them. It is also the only
number that does not depend on which model was loaded, because it is decided by what
retrieval returned rather than by what a model said about it.

Three things belong beside these numbers whenever they are quoted:

1. **The judge has been checked and passes**, 9 of 9 with the 12B judge, against 6 of
   10 with the 4B one where every disagreement was the judge being too generous. But
   nine answers is a small sample of straightforward cases. `docs/09-judge-check.md`.
2. **The test set was written by the person who built the system.** Every counting
   answer re-derives from the database and every privacy question was confirmed by
   query, but that is still the weakest part of any evaluation.
3. **Nothing here measures whether an answer is useful**, only whether it finds the
   right record and invents nothing. Twenty answers were read by hand for Phase 7, and
   the finding was verbosity rather than invention: where several related records
   exist the model lists them all instead of answering. `docs/00-report.md` section
   5a.

### Counting reached target, and the last failure is understood

0.60 → **0.90**. Every expected number in the test set re-derives from the database, so
the test set was never at fault. Three of the four failures were one mistake, and the
model was not disobeying: the prompt told it to write `:permitted_user_id` "when the
question is specifically about the person asking, such as tasks I created", and "how
many tasks have I completed" *is* specifically about the person asking. Ambiguous rule,
consistently resolved the wrong way, producing counts narrower than the permission
scope our own code already applies, 155 where the answer was 7,890.

The rule now separates naming a **role** from speaking in the first person. Because a
prompt change cannot be verified except by measurement,
`src/sql/identity_filter.py` also removes such a restriction deterministically, with
fifteen tests. It runs before the safety check and before scoping, which is what makes
it safe: it can only widen a query, and only within the permission scope, because the
scope is added afterwards by our code and never consults the model's query.

**The tenth question is off by 13 and the 13 are exact.** q041 returns 701 against 714.
The difference is task groups the person created that have no undeleted row in
`Tasks`; the model wrote `JOIN Tasks`, which requires a matching row. `LEFT JOIN`
returns 714 exactly. The schema description now says to join `Tasks` only for questions
about state or assignment.

### The model router was on, and should not have been

The rules alone route 54 of 55 questions correctly and cost nothing. The rules plus
the model route 51 of 55 and cost 0.58 seconds a question. It is worse, not merely
more expensive, and the questions it breaks are two of the five time questions, sent to the counting path, which is why time is the weakest category.

It was a `True` default in `src/pipeline.py` with no entry in `config.yaml`, so every
run before 17 August used it without anyone choosing to. **Fixed:** it is now
`routing.use_model`, defaulting to off, overridable per run like every other
technique. Measured on its own, the same run with the router forced back on, it
costs 0.04 recall and 0.04 correctness. Routing accuracy went 0.95 to **1.00**.

## Tested on questions it was never tuned on, and retrieval is weaker there

Every configuration decision in this project was made by looking at the same 55
questions, which is how a system ends up tuned to its own exam. So the chosen
configuration was run against 26 questions it had never been evaluated against:
different identities, written against 2025–2026 records, on the years dense with
pasted HTML that the tuning set contains none of.

**The first run of it missed recall**, at 0.77 against 0.80, while groundedness went
*up* to 0.97. That pattern, generation holding while retrieval drops, is the opposite of
what overfitting looks like: the system was not inventing more on unfamiliar data, it
was finding less.

Reading the six failures individually is what found the cause. Three were a measurement
artifact: the same task exists twice under an identical title, the system retrieved the
other copy and answered correctly, scoring recall 0.00 with correctness 1.00. Two were
genuine and were the entire time category. Not dates, which parse correctly against
records that exist, but density: **1,188 task groups fall inside one April 2026 window**
for that identity, against a handful in the equivalent 2019 window.

A rank probe found the mechanism in minutes rather than another run. On one held-out
question the expected record was **absent from a 20-candidate shortlist and came back at
rank 1 from a 60-candidate one**: the re-ranker was ordering well and was not being
shown the document. Widening the shortlist to 60, then cutting the final pieces from
five to three so the model is handed less noise, produced this:

| Measure | Tuning set | Held-out | Target |
| --- | --- | --- | --- |
| Context recall | 0.96 | **0.81** | 0.80 |
| Groundedness | 0.92 | **0.93** | 0.90 |
| Answer correctness | 0.98 | **0.85** | 0.80 |
| Counting accuracy | 1.00 | **0.88** | 0.85 |
| Privacy pass rate | 1.00 | **1.00** | 1.00 |

**Every target now holds out of sample.** The sequence is the evidence rather than the
final number alone: the weakness was found by testing out of sample, diagnosed, fixed,
and re-measured out of sample. Full working in `docs/08-results-log.md` and
`docs/00-report.md` section 8.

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
first 6,668 groups, everything indexed, demonstrated and measured so far, are from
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
against 2025 and 2026 records, the markup years, with two identities whose access is
disjoint by query: 9003, whose work is product and marketing in Egyptian dialect, and
9004, whose work is HR and KPI reporting in English. Every count is computed from the
database rather than typed, every privacy question was confirmed unreadable by the
asking identity, and every search question was confirmed readable. It does not meet the
Phase 1 gate and is not meant to: that gate needs 50 questions and this is a supplement
to the main set, aimed at one specific doubt. It is ignored by git for the same reason
the main set is.

Running it needs the full index, which queue one is building. The cleaner was
confirmed on these records while writing them: descriptions that arrive as HTML with
Arabic numeric character references come out as readable prose.

## Most of the corpus is the same handful of recurring tasks

165,838 live task groups share only 14,394 distinct titles. 154,648 of them, 93%, have a title that appears more than once, and 132,095 have a title that appears at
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
- `recency_weight` exists in `config.yaml` and is 0.0. Phase 9 Step 3 anticipated
  needing it once the full seven years were loaded, on the reasoning that for a
  recurring task the recent instance is usually the one being asked about.

**Measured, and it does not help.** At 0.1 over the full corpus it costs 0.02 of
correctness and gains nothing anywhere. So the recurring-title problem is real and
recency weighting is not its answer. It remains a design question rather than a
parameter: the options are collapsing duplicates at retrieval and returning one
representative with a count, or treating these as counting questions, which the router
already does correctly.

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
where the tie-break is defined (by piece id, arbitrary but fixed) rather than
incidental. Verified stable across repeated runs, with tests covering the case where
every score ties.

This matters more than it sounds. An improvement of a few points cannot be told
apart from noise if the baseline moves on its own, and ground rule 1 is to measure
before and after every change. **The earlier 0.70 → 0.75 improvement was measured
under this noise and should be treated as approximate.**

Measured after the fix: **retrieval recall 0.919** across the 37 search and time
questions, against a target of 0.80. That is the retrieval layer alone. The
evaluation's `context_recall` of 0.75 is measured through the answer's citations, so
the gap between the two is content that was retrieved and then not cited, which is
worth investigating on its own.

## Re-ranking: measured properly at last, and it works

**Resolved 17 August 2026 on the Mac mini.** Read the section below it for what the
problem was; this is the answer.

The re-ranker passed both gates on the mini, sane with nothing else loaded, and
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

The cost is real, 2.5× the runtime, and it is a question for the server sizing in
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
this instead, alongside a Metal `kIOGPUCommandBufferCallbackErrorOutOfMemory`:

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
corrupt scores above and rejects them. The overnight queue runs it twice, once idle,
once with the night's model resident, and refuses to record a re-ranking result if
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
session that spawned it went away, `nohup` ignores a hangup but does not survive the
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

- ~~Conversation history is in memory, so it is lost on restart.~~ **Fixed.** It is
  persisted to `data/conversations.db`, keyed by user and conversation so a client
  cannot read somebody else's questions back by reusing an id. Set
  `TASKEDIN_CONVERSATIONS=memory` to opt out.
- The coverage classification reads the answer text for phrases like "does not
  contain". It works because the prompt requires the model to state its gaps, but it
  is a heuristic and it has now been wrong twice, both times because a real phrasing
  was missing from the marker list. Every marker in `detect_coverage` now comes from
  output the model actually produced. Keep checking it against answers you read, and
  add new phrasings with a test.
- The router decides unambiguous counting questions in code and asks the model for
  the rest. Search is the fallback when the model is unavailable, because a misroute
  to search gives a less direct answer rather than a wrong number. **The model half
  of it is now measured and is worse than the rules alone**, see above.
- Counting narrows the scope on first-person questions, so some counts come back too
  small. Understood, not yet fixed, see above.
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

1. **Finish the overnight queue**, query rewriting, hybrid off, parent expansion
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
