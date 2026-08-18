# What is left to do before the POC is ready

Rewritten 18 August 2026, after both experiment queues finished — 34 steps, no
failures. Every duration below is either **measured on the mini** or marked
**estimated**.

Read `docs/01-status.md` for what the system is and `docs/08-results-log.md` for the
numbers. This file is only about what remains.

---

## 1. The verdict, in one paragraph

**Every target is met on both test sets** — the 55 questions the system was tuned on
and 26 held-out questions on later records with different identities that informed no
decision here. Tuning set: recall 0.96, groundedness 0.92, correctness 0.98, counting
1.00, privacy 1.00. Held-out: 0.81, 0.93, 0.85, 0.88, 1.00. Four experiment queues, 44
steps, no failures. The judge that produces two of those numbers was checked against a
person at 9 of 9. What remains is not measurement: it is one ops task, three business
decisions, and the work that only makes sense once real employees are asking real
questions.

Every run, in order:

Every run, in order:

| Run | Corpus | Recall | Grounded | Correct | Counting | Privacy |
| --- | --- | --- | --- | --- | --- | --- |
| laptop baseline | 6,668 | 0.70 | 0.80 | 0.50 | 0.62 | **1.00** |
| laptop, SQL fix | 6,668 | 0.75 | 0.83 | 0.55 | 0.70 | **1.00** |
| mini, gemma3:12b | 6,668 | 0.91 | 0.90 | 0.85 | 0.60 | **1.00** |
| + re-ranking | 6,668 | 0.95 | 0.93 | 0.85 | 0.60 | **1.00** |
| + counting and router fixes | 6,668 | 0.95 | 0.92 | 0.94 | **0.90** | **1.00** |
| + language fix | 6,668 | 0.95 | 0.88 | 0.95 | 0.90 | **1.00** |
| **best config** | 6,668 | **0.99** | 0.92 | 0.95 | 0.90 | **1.00** |
| **best config, 3 pieces** | 6,668 | **0.99** | 0.91 | **0.96** | 0.90 | **1.00** |
| full volume, old config | 165,838 | 0.79 | 0.85 | 0.84 | 0.60 | **1.00** |
| **full volume, best config** | **165,838** | **0.94** | **0.90** | **0.95** | **0.90** | **1.00** |
| target | | 0.80 | 0.90 | 0.80 | 0.85 | 1.00 |

Three things that table hides and are worth saying out loud:

- **The jump from 0.75 to 0.91 was the machine, not the system.** Nothing in the
  pipeline changed between those two runs.
- **Full volume with the old configuration missed two targets** — recall 0.79 and
  groundedness 0.85. The fixes are what carry it at scale, not the slice being easy.
- **`context_precision` was measured for the first time**, having read "not measured"
  since the project began. 0.24 at five pieces, 0.40 at three.

---

## 2. Built but never run — all of it now run

Every one of these was a place nobody had checked, and between them they found the
language defect, the refusal-scoring bug and a configured collection that did not
exist.

| # | What | Result |
| --- | --- | --- |
| 2.1 | The demonstration end to end | **ok**, on the full corpus |
| 2.2 | The API against real data | **ok.** 401 without an identity header; a counting question returning a database-verified number; an Arabic search question answered in Arabic with citations over 290,903 pieces. It also exposed `qdrant.collection` naming a collection nothing had ever built |
| 2.3 | `eval/check_judge.py` with the 12B judge | **9 of 9.** It also exposed the language defect and the refusal-detector bug |
| 2.4 | Integration tests on the mini | **34 passed** |

---

## 3. Code fixes still needed

### 3.1 Fixes written but not yet measured

**Confirmed by runs 3 and 4.** These five changes landed after run 2 and are now
measured in effect: correctness went 0.55 → 0.85 and all three unanswerable questions
score correctly. Kept here as the record of what each was for.

| Fix | What it does | Expected effect |
| --- | --- | --- |
| Judge refusal handling | A refusal matching a refusal scores correct | Verified in isolation: all 3 unanswerable questions went 0.0 → 1.0. Should lift overall correctness by about **+0.05** |
| Deleted groups excluded by the permission condition | Soft-deleted task groups were left to the generated query to exclude, and 15 of them were being counted in one identity's completed-task total | Counting accuracy. Verified: the demonstration count went from 7,905 to 7,890, which matches the independently verified figure and the test set |
| Counting failure falls back to search | A rejected count no longer dead-ends | Small correctness gain on counting and unanswerable |
| Invalid SQL is a rejection, not a crash | Model wrote `AND LIKE '%...%'` with no column; the request died | Removes 1 hard failure per run |
| Internal reasons no longer shown to users | Scoping internals were being displayed | No metric effect; user-facing correctness |

### 3.1a The two fixes, now made and measured

Both were held while the queues ran, because each of their runs differs from the
baseline in exactly one setting and changing the system underneath would have made
every remaining result differ in two.

| Fix | What it did |
| --- | --- |
| **Model router off** | Routing accuracy 0.95 → **1.00**. Isolated in its own run: forcing it back on costs 0.04 recall and 0.04 correctness. It had no `config.yaml` entry and was a `True` default, so every run before 17 August used it without anyone choosing to |
| **Counting scope** | Counting 0.60 → **0.90**. The model was obeying an ambiguous prompt rule, not ignoring a clear one. Fixed in the rule and again deterministically in `src/sql/identity_filter.py`, which runs before scoping so it can only widen within the permission scope |
| **Answer language** (added after) | Wrong-language answers 40% → **7%**, and 100% → 0% on privacy, unanswerable and time questions. The language is now decided by our own detector instead of inferred by the model |

### 3.1b The one counting question still wrong, and exactly why

q041 went from a refusal to **701 against an expected 714**. The 13 missing are exact:
task groups the person created that have **no undeleted row in `Tasks`**. The model
wrote `JOIN Tasks`, which requires a matching row; `LEFT JOIN` returns 714 exactly.

The schema description now says to join `Tasks` only for questions about state or
assignment. `scripts/check_counting.py` measures the ten counting questions in two
minutes rather than inside a fifty-minute run, which is what makes the SQL prompt
iterable at all.

### 3.2 Genuinely unfinished

| # | What | Blocked by | Effort |
| --- | --- | --- | --- |
| 3.2a | **Firebase chat ingestion** | The export has not arrived. `FirebaseChatSource.chat_for_tasks` raises `NotImplementedError` on purpose rather than guessing the layout | **1–2 days** once the export exists (estimated). The pipeline door already exists; this is the source behind it |
| 3.2b | **Attachment contents** | Nothing. The splitter is written and tested, but nothing calls it | **2–4 hours** (estimated). Section 20 asks whether spreadsheet contents need answering from — that is a decision, not code |
| 3.2c | ~~Conversation history survives restart~~ | **Done.** SQLite-backed, keyed by user and conversation, bounded, and a write failure cannot take an answer down with it |
| 3.2d | ~~Piece-level evidence in the test set~~ | **Done.** `context_precision` is measured for the first time: 0.24 at five pieces, **0.40 at three** |

### 3.3 Known weaknesses, deliberately left

Listed so nobody discovers them and thinks they were missed.

- `estimate_tokens` is word-based, not a real tokeniser, so chunk sizes are
  approximate. On real data this barely matters: task text is short and only 1.11
  pieces are produced per group. It will matter when chat arrives.
- The coverage classification reads the answer text for phrases. It is a heuristic
  and has now been wrong three times, each because a real phrasing was missing. The
  refusal detector, which is the same idea in the evaluation harness, has been
  rewritten as a pattern with 28 tests; `detect_coverage` in `src/generate/answer.py`
  has not, and is the remaining instance of the pattern.
- Reporters are excluded from access pending a decision (see section 7).

---

## 4. What the numbers already point at

### 4.1 Re-ranking works, and it fixed the category that was worst

Answered on the mini, and it overrides everything the laptop implied. Recall 0.91 →
0.95, groundedness 0.90 → 0.93, **time questions 0.40 → 0.60**, English search
0.88 → 1.00. It costs 2.5× the runtime, which is a server-sizing question rather than
a reason to turn it off. **Keep it.**

The laptop could not measure this at all: under memory pressure the re-ranker
returned silently wrong scores — the English filler "The quick brown fox…"
outranking an exact Arabic match — with no exception raised, just a Metal
`kIOGPUCommandBufferCallbackErrorOutOfMemory` on stderr. `scripts/check_reranker.py`
now gates it, twice, once idle and once under the night's real load.

### 4.2 Time is still the weakest category, and the cause is now known

Recall 0.40, and 0.60 with re-ranking. Two theories were wrong and one is right:

- **Not the date filter.** Measured directly: 0.40 with it on, 0.30 with it off. It
  helps. The suspicion that it removed answers before ranking was wrong.
- **Not the model.** The 12B model did not fix it.
- **It is partly routing.** Two of the five time questions are sent to the counting
  path by the model router, which the rules alone route correctly. That is 40% of the
  category lost before retrieval runs. Section 3.1a.

### 4.3 Counting: the SQL path finds the records and then over-restricts them

Counting recall is 1.00 — the right records are always found. Accuracy is 0.60
because three of the four failures add an identity condition the permission scope
already covers, and one has its query rejected and falls back to search. Every wrong
count is **too small**, never too large. Section 3.1a has the fix.

### 4.4 The judge moves the headline more than the experiments do

Re-ranking changed correctness by −0.01, and both questions behind that change were
judge errors, not system errors. On one, two near-identical correct refusals scored
1.0 and 0.0. Until the judge check is re-run, **correctness and groundedness cannot
resolve differences smaller than about 0.05.** Recall, counting and privacy can.

---

## 5. What is actually left

Everything measurable has been measured: three queues, 42 steps, no failures, plus the
judge check, the generalisation run and the API verification. What remains is in four
groups, and the first is now a real engineering task rather than a formality.

### The one measured weakness — retrieval on dense recent data

Held-out recall is 0.77 against a 0.80 target, and the entire time-questions category
scores 0.00. The cause is density, not dates: 1,188 task groups fall inside a single
month's window for one identity, where the equivalent 2019 window held a handful.

Two directions, neither tried, neither claimed:

- **Rank better inside the window.** The date filter narrows to 1,188 and then five
  pieces are chosen by relevance. More candidates before re-ranking, or a different
  ordering inside a date window, is the obvious first experiment.
- **Answer the question that was asked.** *What tasks were done in April 2026* has
  1,188 valid answers. Pinpointing one is the wrong shape; summarising the period, or
  routing it to counting, may be right. That is a design decision, not a parameter.

**This should be settled before anyone relies on the search path for recent work**,
which is most work.

### Needs a person at the machine — about 35 minutes

| # | What | Why it cannot be automated |
| --- | --- | --- |
| 5.1 | Read twenty answers, Phase 7 | It is how all three defects in the report were found. Every one came from reading output, not from a score |
| 5.2 | Read ten answers from each model, Phase 8 Step 4 | Dialect quality is not captured by any metric. The model decision rests on numbers alone |

### Decisions the data cannot make

1. **Are reporters meant to have read access?** Currently excluded. One flag either way.
2. **How should recurring tasks be answered?** Section 6.
3. **Does answering from attachment contents matter?** Changes scope.

### Out of scope, so not waiting on anything

- **Firebase chat and voice recordings.** Excluded from the POC by decision on
  18 August. `FirebaseChatSource` stays as an unimplemented door for a later phase.
- **Reading 30 real chat threads**, the Phase 0 criterion. It was written for a system
  that included chat; this one does not.

---

## 5a. So how many hours are left?

**One engineering task of unknown size** — retrieval on dense recent data, where the
first experiment is an hour and the answer may be a design decision rather than a
parameter. Then **35 minutes of reading** that no queue can do, and three decisions.

Everything else is done.

---

## 6. The finding that most affects the design

**93% of task groups share a title with another one.** 165,838 groups, 14,394
distinct titles; the most common single title appears 7,321 times. These are
recurring operational tasks — the same work raised daily, weekly or monthly.

The design document does not anticipate this, and it changes what good retrieval
means. A question matching a recurring title has thousands of near-identical
candidates, so the top five are five arbitrary instances of the same task and answer
nothing.

This needs a decision, not just a parameter:

- **Option A — recency weighting.** Already implemented, off by default. Cheapest.
  Step 14 of the queue measures it. Right when the person means "the latest one".
- **Option B — collapse duplicates at retrieval.** Return one representative per
  recurring title plus a count. Not implemented. **1–2 days** (estimated).
- **Option C — treat these as counting questions.** The router already sends "how
  many times did we do X" to SQL, which is exactly right for this data shape. Costs
  nothing; worth stating explicitly as a design strength.

Recommendation: measure A (step 14 of the queue), state C as already working, and
raise B as a scoping question rather than building it speculatively.

---

## 7. Decisions the data cannot make

These block nothing technically but change what the system should do. All six are in
`docs/03-phase0-data-summary.md`; these three matter most.

1. **Are reporters meant to have read access?** Currently excluded, because showing
   somebody less than they are entitled to is an annoyance and showing them more is a
   disclosure. One flag either way. The data cannot settle it.
2. **How should recurring tasks be answered?** Section 6.
3. **Does answering from attachment contents matter?** Section 3.2b. Changes scope.

---

## 8. What still cannot be done on this machine

| | Why | Where it belongs |
| --- | --- | --- |
| **Any latency figure for real users** | Batch measurements, one request at a time. Nothing here says what happens under concurrent load | The 24–48GB GPU server in design section 16 |
| **Anything about the Firebase chat** | The export does not exist | Nowhere yet |

What the mini did clear, for the record: `gemma3:12b` runs entirely on its GPU,
re-ranking is measurable and correct, the Phase 8 comparison ran, and the full 165,838
group corpus was ingested in 4 hours 44 minutes and evaluated three times.

---

## 9. If the numbers are questioned, these are the honest answers

Written because the numbers are good, and good numbers invite the question of what is
wrong with them.

- **The test set is ours.** 55 questions written against real records by the person
  building the system. Every counting answer re-derives from the database and every
  privacy question was confirmed by query, but a test set written by the builder is
  the weakest part of any evaluation and this one is no exception.
- **`context_precision` is 0.24, or 0.40 at three pieces.** Low-sounding, and it is
  the metric with no target in the plan. The ceiling is set by the test set recording
  roughly one evidence piece per question against five slots returned, so most of the
  gap is structural rather than a retrieval failure.
- **Groundedness is judged by a model.** It agrees with a person 9 of 9, on nine
  straightforward cases. It has not been shown to agree on hard ones.
- **Nothing measures the answer a person would actually want.** Every metric here is
  about finding the right record and not inventing things. Whether the answer is
  *useful* is Phase 7's read-twenty-answers step, which is still outstanding.
- **The corpus is real but the questions are not from real users.** Nobody has asked
  this system a question it was not built to expect.

---

## 10. Housekeeping

The `docs/` files are numbered in reading order; the README carries the table. If you
add one, number it and add the row — an unnumbered doc will not get read.

Commit before starting any experiment, so that a bad one can be undone without losing
the fixes. The pre-commit hook blocks anything staged under `data/`, which is where
every file containing real task titles lives.
