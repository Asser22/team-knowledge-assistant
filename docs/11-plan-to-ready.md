# What is left to do before the POC is ready

Rewritten 17 August 2026 on the Mac mini, with the overnight queue at step 11 of 19.
Every duration below is either **measured on the mini** or marked **estimated**.
Nothing here is a guess dressed up as a plan.

Read `docs/01-status.md` for what the system is, and `docs/08-results-log.md` for the
numbers. This file is only about what remains.

---

## 1. The verdict, in one paragraph

The system works end to end on real company data with the model the design specifies,
and **four of the five targets are met**: recall 0.91, groundedness 0.90,
correctness 0.85, privacy 1.00. Counting accuracy is 0.60 against a target of 0.85,
and the cause is understood — the generated SQL narrows the scope on first-person
questions, so counts come back too small. Two caveats attach to all of it: the corpus
is the oldest 4% of the data, and the judge that produces two of those four figures
has never been checked with the current model. **The POC is presentable today with
honest framing. It is about ten hours from being measured well enough to make
engineering decisions from**, and roughly seven of those are unattended.

Four measured runs:

| Run | Machine | Model | Recall | Grounded | Correct | Counting | Privacy |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | laptop | 4b | 0.70 | 0.80 | 0.50 | 0.62 | **1.00** |
| 2 | laptop | 4b | 0.75 | 0.83 | 0.55 | 0.70 | **1.00** |
| 3 | **mini** | **12b** | **0.91** | **0.90** | **0.85** | 0.60 | **1.00** |
| 4 | mini | 12b, re-ranking | **0.95** | **0.93** | 0.84 | 0.60 | **1.00** |
| target | | | 0.80 | 0.90 | 0.80 | 0.85 | 1.00 |

The jump between runs 2 and 3 is the machine, not the system. Nothing in the
pipeline changed between them.

---

## 2. Built but never run — the highest risk items

These are not known bugs. They are places where nobody has checked, which is where
the last three real bugs came from. Each is cheap.

| # | What | State | Time |
| --- | --- | --- | --- |
| 2.1 | **Run the demonstration end to end** | **Still outstanding on the mini.** Its questions and identity selection were changed after the last time it ran. If a curated question no longer lands on that person's records, the demo shows an empty result and looks like a broken system. Do this before presenting | **10 min** |
| 2.2 | **Run the API against real data** | **Still outstanding.** It has only ever been exercised against fixtures. The collection name, the database URL and the identity header all have to line up, and that combination has never been run | **15 min** (estimated) |
| 2.3 | **Run `eval/check_judge.py` with the 12B judge** | **Still outstanding, and it is the blocking one.** Run once with a 4B judge and it failed: 6 of 10, every disagreement too lenient | **40 min** (35 min of your reading, 5 min compute) |
| 2.4 | **Re-run the integration tests on the mini** | 34 tests against real Qdrant and real models. The 455 unit tests pass here; the integration set has not been run since the move | **10 min** (estimated) |

**2.3 is the one I would not skip**, and it has become more important rather than
less. Re-ranking changed correctness by −0.01, and reading the two questions behind
that shows both were the judge, not the system. A judge that moves a headline number
by more than the experiment does is the first thing to fix.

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

### 3.1a The two fixes that are understood but not yet made

Both are held deliberately until the queue finishes. Every experiment in it differs
from the baseline in exactly one setting, and changing the system underneath would
make each remaining result differ in two. That is ground rule 2.

| Fix | What it is | Effort | Expected effect |
| --- | --- | --- | --- |
| **Turn the model router off** | `use_model_router` is a `True` default in `src/pipeline.py` with no `config.yaml` entry, so no run has ever had it off. Measured: rules alone 54/55, rules plus model 51/55 at 0.58s a question | **15 min** to add the switch, **30 min** to re-measure | The two time questions it misroutes are 40% of that category. Should lift time recall and cost nothing |
| **Fix the counting scope** | The model adds `AssigneeId = :permitted_user_id` on top of a permission scope that already covers creator **or** assignee, so counts come back too small. Needs a negative instruction or a rejection check, not another worked example | **1 h** to fix, **30 min** to re-measure | The one missed target. Three of the four failures are this |

### 3.2 Genuinely unfinished

| # | What | Blocked by | Effort |
| --- | --- | --- | --- |
| 3.2a | **Firebase chat ingestion** | The export has not arrived. `FirebaseChatSource.chat_for_tasks` raises `NotImplementedError` on purpose rather than guessing the layout | **1–2 days** once the export exists (estimated). The pipeline door already exists; this is the source behind it |
| 3.2b | **Attachment contents** | Nothing. The splitter is written and tested, but nothing calls it | **2–4 hours** (estimated). Section 20 asks whether spreadsheet contents need answering from — that is a decision, not code |
| 3.2c | **Conversation history survives restart** | Nothing. It is in memory | **2–3 hours** (estimated). Adequate as-is for a POC that measures correctness |
| 3.2d | **Piece-level evidence in the test set** | Nothing but effort | **3–4 hours** (estimated). Without it `context_precision` cannot be measured at all — it is the one metric currently reported as "not measured" |

### 3.3 Known weaknesses, deliberately left

Listed so nobody discovers them and thinks they were missed.

- `estimate_tokens` is word-based, not a real tokeniser, so chunk sizes are
  approximate. On real data this barely matters: task text is short and only 1.11
  pieces are produced per group. It will matter when chat arrives.
- The coverage classification reads the answer text for phrases. It is a heuristic
  and has been wrong twice, both times because a real phrasing was missing.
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

## 5. Experiments, in priority order

All durations **measured on the mini** unless marked estimated. A "run" means the
55-question evaluation: 28 minutes with re-ranking off, 70 with it on.

### Tier 1 — the overnight queue. ≈ 7 hours 30 min, unattended

`bash scripts/overnight.sh` runs all of these in order, resumes itself after an
interruption, and skips any step whose dependency failed. Steps 1–10 are done.

| Step | Experiment | Time | Decides | State |
| --- | --- | --- | --- | --- |
| 9 | Baseline, `gemma3:12b` | 28 min | The number you present | **done** |
| 10 | Re-ranking on | 70 min | The headline unknown. See 4.1 | **done** |
| 11 | Query rewriting on | ~35 min | On the laptop it produced nonsense Arabic variants and cost a correct result | running |
| 12 | Hybrid off | ~26 min | What sparse retrieval contributes on Arabic | queued |
| 13 | Parent expansion off | ~28 min | | queued |
| 14 | Recency weight on | ~28 min | Targets the recurring-task problem in section 6 directly | queued |
| 15 | Model comparison, `gemma3:12b` against Fanar-1-9B | ~1 h | Phase 8. Impossible on the laptop | queued |
| 16 | **Full ingestion, all 165,838 groups** | **~3 h 45** (measured rate 13.6 groups/s) | Time, not capability | queued |
| 17 | Full-volume evaluation | ~35 min | Phase 9 requires privacy re-verified at full volume. Expect recall to fall | queued |
| 18–19 | Comparisons and the Phase 10 page | 2 min | Mechanical | queued |

### Tier 2 — attended, and needed before presenting. ≈ 2 hours

| # | What | Time | Why |
| --- | --- | --- | --- |
| 5.1 | **The judge check with the 12B judge** | **40 min** | Gates correctness and groundedness. Cannot be automated: it shows you ten answers and asks for your score |
| 5.2 | Read the comparisons and write the conclusions into `docs/08-results-log.md` | **45 min** | Ground rule 3. The script pairs the runs; deciding what they mean is the work |
| 5.3 | Run the demonstration once and watch it | **10 min** | Item 2.1. Never run since its questions changed |
| 5.4 | Refresh `docs/01-status.md` and read `docs/14-results-summary.md` | **20 min** | The summary page anyone reviewing this will read first |

### Tier 3 — the two known fixes, and re-measuring them. ≈ 2 hours 15 min

Only after tier 1 finishes. Section 3.1a says why.

| # | What | Time |
| --- | --- | --- |
| 5.5 | Model router off, with a `config.yaml` switch, then re-measure | 45 min |
| 5.6 | Counting scope fix, then re-measure | 1 h 30 |

### Tier 4 — the representativeness problem. ≈ 1 hour 30 min

| # | Experiment | Time | Why |
| --- | --- | --- | --- |
| 5.7 | Ingest a **recent** slice (2025–2026) | **8 min** at the measured rate | Everything measured so far is 2019–2021, which contains no HTML at all. Two thirds of the corpus is in the markup years |
| 5.8 | Write ~15 questions against that slice and run them | **20 min** writing + **30 min** run | The current test set only covers the old slice |

**This tier changes what the numbers mean more than any tuning in tier 3.**
Step 16 of the queue loads the recent years too, but the test set does not reach
them, so full-volume recall and *recent-data* recall are different questions.

---

## 5a. So how many hours are left?

| | Hours | Attended? |
| --- | --- | --- |
| Tier 1, the rest of the overnight queue | **7.5** | no |
| Tier 2, before presenting | **2** | yes |
| **Subtotal: a fully measured POC** | **9.5** | ~2 attended |
| Tier 3, the two known fixes | 2.25 | yes |
| Tier 4, the recent slice | 1.5 | mostly yes |
| **Total, everything this machine can answer** | **13.25** | |

Not in that total, because no number of hours clears them: Firebase chat ingestion
(1–2 days once the export arrives), reading 30 real chat threads for the Phase 0
gate, and the three decisions in section 7.

**The POC is presentable before any of this**, with four of five targets met and the
caveats stated. Tier 2 is what makes it defensible under questioning.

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

The mini cleared most of what the laptop could not do. What remains:

| | Why | Where it belongs |
| --- | --- | --- |
| **Any latency figure for real users** | These are batch measurements on a desktop with one request at a time. Nothing here says what happens under concurrent load | The 24–48GB GPU server in design section 16 |
| **Re-ranking at production speed** | It works correctly here, but it takes 2.5× the runtime. Whether that is acceptable is a sizing decision, not a quality one | Same server |
| **Anything about the Firebase chat** | The export does not exist yet | Nowhere yet |

What the mini *did* clear, for the record: `gemma3:12b` runs entirely on its GPU at
28 minutes for 55 questions, re-ranking is measurable and correct, and the Phase 8
model comparison is a queued step rather than an impossibility.

---

## 9. Suggested order

**Now, unattended.** The queue is already doing it. `bash scripts/overnight.sh
--resume` picks it up if anything interrupts, and launchd restarts it after a reboot.

**When it finishes** (≈ 2 hours, attended, and this is what makes the POC
defensible rather than merely presentable):

1. 5.1 judge check — 40 min
2. 5.2 read the comparisons, write the conclusions — 45 min
3. 5.3 demonstration run, watched — 10 min
4. 5.4 refresh status, read the summary page — 20 min

**Then, if there is time before the presentation** (≈ 2 hours 15 min):

5. 5.5 model router off — 45 min
6. 5.6 counting scope fix — 1 h 30

Doing 5 and 6 turns "four of five targets met, and here is why the fifth is not" into
"five of five". Not doing them is defensible: the cause of both is written down and
the failure direction is safe.

---

## 10. Housekeeping

The `docs/` files are numbered in reading order; the README carries the table. If you
add one, number it and add the row — an unnumbered doc will not get read.

Commit before starting any experiment, so that a bad one can be undone without losing
the fixes. The pre-commit hook blocks anything staged under `data/`, which is where
every file containing real task titles lives.
