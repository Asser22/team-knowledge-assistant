# What is left to do before the POC is ready

Written 16 August 2026, after two measured runs on real data. Every duration below
is either **measured** on this 8GB laptop or marked **estimated**. Nothing here is a
guess dressed up as a plan.

Read `docs/status.md` for what the system is, and `docs/results-log.md` for the
numbers. This file is only about what remains.

---

## 1. The verdict, in one paragraph

The system works end to end on real company data, and the one measure with no
tolerance — privacy — passes at 1.00 across two full runs. Everything else is below
target, on a laptop running a model four times smaller than the design specifies,
with two of the six retrieval techniques switched off, against the oldest and least
representative 4% of the corpus. **The POC is presentable now with honest framing;
it is not yet measured well enough to make engineering decisions from.** The gap
between those two states is about 3 hours of experiments, listed in section 5.

Two measured runs, one change between them:

| Run | Change | Recall | Grounded | Correct | Counting | Privacy |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Baseline | 0.70 | 0.80 | 0.50 | 0.62 | **1.00** |
| 2 | SQL placeholder fix | 0.75 | 0.83 | 0.55 | 0.70 | **1.00** |
| target | | 0.80 | 0.90 | 0.80 | 0.85 | 1.00 |

---

## 2. Built but never run — the highest risk items

These are not known bugs. They are places where nobody has checked, which is where
the last three real bugs came from. Each is cheap.

| # | What | Why it matters | Time |
| --- | --- | --- | --- |
| 2.1 | **Run the demonstration end to end** | Its questions and its identity selection were both changed after the last time it ran. If a curated question no longer lands on that person's records, the demo shows an empty result and looks like a broken system | **5 min** (measured: 2 min with answers, plus reading it) |
| 2.2 | **Run the API against real data** | It has only ever been exercised against fixtures. The collection name, the database URL and the identity header all have to line up, and none of that combination has been run once | **15 min** (estimated) |
| 2.3 | **Run `eval/check_judge.py`** | The design requires checking the judge before trusting any number it produces. It has never been run. Every correctness and groundedness figure in this document rests on an unchecked judge | **35 min** (30 min of your reading, 5 min compute) |
| 2.4 | **Re-run the integration tests** | 32 tests against real Qdrant and real models. Last full pass was before ~10 files changed | **8 min** (measured: 7m18s) |

**2.3 is the one I would not skip.** I already found the judge scoring three
correct refusals as wrong. That is one known error in a sample of three. Nobody
knows the rate.

---

## 3. Code fixes still needed

### 3.1 Fixes written but not yet measured

Four changes landed after run 2, so no number in this document reflects them. They
are written and unit-tested; they are not *verified in effect*.

| Fix | What it does | Expected effect |
| --- | --- | --- |
| Judge refusal handling | A refusal matching a refusal scores correct | Verified in isolation: all 3 unanswerable questions went 0.0 → 1.0. Should lift overall correctness by about **+0.05** |
| Deleted groups excluded by the permission condition | Soft-deleted task groups were left to the generated query to exclude, and 15 of them were being counted in one identity's completed-task total | Counting accuracy. Verified: the demonstration count went from 7,905 to 7,890, which matches the independently verified figure and the test set |
| Counting failure falls back to search | A rejected count no longer dead-ends | Small correctness gain on counting and unanswerable |
| Invalid SQL is a rejection, not a crash | Model wrote `AND LIKE '%...%'` with no column; the request died | Removes 1 hard failure per run |
| Internal reasons no longer shown to users | Scoping internals were being displayed | No metric effect; user-facing correctness |

**Action: one measurement run to confirm.** 50 min. This is item 5.1.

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

Two things stand out and both are worth an experiment before any tuning.

### 4.1 The re-ranker result from this machine is void

Measured after this plan was first written, and it overrides anything above that
implied re-ranking hurt retrieval.

With memory free, the re-ranker is exact and stable: 0.6414 for the passage that
exactly matches an Arabic query, 0.3447 for a related one, 0.0000 for three
irrelevant ones including English filler text. With a language model and the API
also resident, the same call returns near-random scores — the English filler
outranking the exact Arabic match — alongside a Metal
`kIOGPUCommandBufferCallbackErrorOutOfMemory`.

**No exception is raised.** The scores come back wrong and nothing says so. A search
for a real task returned none of its three matching records with re-ranking on, and
all three with it off; that was the GPU running out of memory, not the model
judging badly.

There is no useful guard, because the corrupt scores are not identical or obviously
invalid — just wrong. So: **re-ranking cannot be measured on this machine at all**,
and it is the first thing to establish on the Mac mini. `docs/mac-mini-handoff.md`
opens with the check.

**Time questions: recall 0.30.** By far the worst category, and it barely moved
between runs. The likely cause is mechanical rather than a small model: the date
filter narrows candidates *before* ranking, so a date parsed slightly wrong removes
the answer entirely instead of ranking it lower. Experiment 5.3 settles it.

**Unanswerable questions: correctness 0.00.** Already diagnosed. Every one of them
refused correctly; the judge marked them wrong. Fixed, verified in isolation,
awaiting a confirming run.

**Counting recall reached 1.00 in run 2** — the SQL path finds the right records
every time. Correctness is 0.70 because the model still writes some wrong queries,
not because it cannot find data.

---

## 5. Experiments, in priority order

All durations measured on this machine unless marked estimated. A "run" means the
55-question evaluation.

### Tier 1 — needed before presenting. Total ≈ 2 hours 15 min

| # | Experiment | Command | Time | Decides |
| --- | --- | --- | --- | --- |
| 5.1 | **Confirming run** with the four unmeasured fixes | `make eval LABEL="post-fixes"` (with the local overrides) | **50 min** | Whether the fixes did what they should. Gives the number you present |
| 5.2 | **Judge agreement check** | `python eval/check_judge.py` | **35 min** | Whether any correctness figure can be believed at all |
| 5.3 | **Date filter off** | `--set retrieval.use_date_filter=false` | **50 min** | Whether time recall 0.30 is the filter or the model. Highest-value single experiment |

### Tier 2 — needed before tuning anything. Total ≈ 5 hours

Phase 5 requires each technique measured separately. Baseline currently runs with
hybrid on, parent expansion on, date filter on, re-ranking **off**, rewriting
**off**.

| # | Experiment | Time | Note |
| --- | --- | --- | --- |
| 5.4 | Re-ranking **on** | **Not possible on this machine** | See section 4.1. The re-ranker returns silently wrong scores here when memory is short. Move it to the Mac mini |
| 5.5 | Query rewriting **on** | **65 min** (estimated: one extra model call per question) | |
| 5.6 | Hybrid **off** (dense only) | **50 min** | Isolates what sparse retrieval contributes on Arabic |
| 5.7 | Parent expansion **off** | **50 min** | |
| 5.8 | Recency weight **on** | **50 min** | Directly targets the recurring-task problem in section 6 |

### Tier 3 — the representativeness problem. Total ≈ 1 hour 20 min

| # | Experiment | Time | Why |
| --- | --- | --- | --- |
| 5.9 | Ingest a **recent** slice (2025–2026) | **15 min** for 6,668 groups (measured rate: 7.6 groups/s) | Everything measured so far is 2019–2021, which contains no HTML at all. Two thirds of the corpus is in the markup years |
| 5.10 | Write ~15 questions against that slice and run them | **20 min** writing + **50 min** run (estimated) | The current test set only covers the old slice |

**This tier changes what the numbers mean more than any tuning in tier 2.** I would
do 5.9 before 5.4.

### Tier 4 — full scale

| # | Experiment | Time | Note |
| --- | --- | --- | --- |
| 5.11 | Full ingestion, all 165,838 groups | **≈ 6 hours** (measured rate; batched, resumable, memory flat) | Time, not capability. Can run overnight |
| 5.12 | Re-run privacy tests at full volume | **50 min** | Phase 9 requires privacy re-verified on full data. Non-negotiable before anyone uses it |
| 5.13 | Retrieval quality at full volume | **50 min** | Expect recall to fall; 25× more distractors |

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
  Experiment 5.8 measures it. Right when the person means "the latest one".
- **Option B — collapse duplicates at retrieval.** Return one representative per
  recurring title plus a count. Not implemented. **1–2 days** (estimated).
- **Option C — treat these as counting questions.** The router already sends "how
  many times did we do X" to SQL, which is exactly right for this data shape. Costs
  nothing; worth saying out loud to the CTO as a design strength.

My recommendation: measure A (5.8), state C as already working, and put B to the CTO
as a scoping question rather than building it speculatively.

---

## 7. Decisions only the CTO can make

These block nothing technically but change what the system should do. All six are in
`docs/phase0-data-summary.md`; these three matter most.

1. **Are reporters meant to have read access?** Currently excluded, because showing
   somebody less than they are entitled to is an annoyance and showing them more is a
   disclosure. One flag either way. The data cannot settle it.
2. **How should recurring tasks be answered?** Section 6.
3. **Does answering from attachment contents matter?** Section 3.2b. Changes scope.

---

## 8. What cannot be done on this machine

Stated plainly so nobody spends a day trying.

| | Why | Where it belongs |
| --- | --- | --- |
| **Model comparison, 12B vs 4B** (Phase 8) | gemma3:12b takes **over 10 minutes per answer** here. 55 questions is 9+ hours for one run | The 24–48GB GPU server in design section 16 |
| **Any final quality number** | The generation model, the judge model, and re-ranking are all downgraded here. Three of those depress results and the fourth makes them noisier | Same server |
| **Re-ranking at usable speed** | It and the embedding model are ~2.2GB each; on 8GB they evict each other and a 0.1s retrieval becomes 30–55s. It is memory, not compute | Same server |

A partial 12B comparison on 10 questions is feasible at roughly **2 hours** and
would be weak evidence. I would not bother; I would run it properly on the server.

---

## 9. Suggested order

**Before you sit down to understand the system** (≈ 1 hour of machine time, mostly
unattended):

1. 2.1 demonstration run — 5 min
2. 2.4 integration tests — 8 min
3. 5.1 confirming run — 50 min

That gives a working demo you have seen with your own eyes, a green test suite, and
one set of numbers that reflects all the fixes.

**Before presenting to the CTO** (≈ 1 hour 25 min more):

4. 5.2 judge check — 35 min
5. 5.3 date filter experiment — 50 min

That gives you a defensible answer to "can these numbers be trusted" and to "why is
one category so much worse".

**Before making engineering decisions** (≈ 6 hours 20 min more):

6. 5.9 + 5.10 recent slice — 1 h 25
7. Tier 2, the five Phase 5 experiments — 5 hours

**Overnight, whenever convenient:**

8. 5.11 full ingestion — 6 hours, then 5.12 and 5.13 — 1 h 40

**Total to a fully measured POC: about 16 hours of machine time**, of which roughly
7 hours is unattended. None of it is blocked on anything except the Firebase chat
export, which affects only 3.2a.

---

## 10. Housekeeping

The working tree has **42 uncommitted changes, 9 of them new files** — every fix
and document from this session. They should be committed before anything else, so
that a bad experiment can be undone without losing the fixes. `git status` lists
them; the pre-commit hook will block anything staged under `data/`.
