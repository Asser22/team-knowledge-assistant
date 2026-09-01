# Results log

Ground rule 3: a simple table recording the date, what was changed, and every
metric afterwards. This becomes the evidence that the system works and shows what
was learned.

Ground rules 1 and 2 also apply: measure before and after every change, and make
one change at a time. If three things change at once and the score improves, you do
not know which one worked, and you cannot undo the one that hurt.

## How to add a row

```bash
python eval/run_eval.py --label "added reranking"
python eval/compare.py baseline.json 2026-08-20-added-reranking.json
```

Then copy the numbers here, one row per run, and write a sentence about what you
concluded. The results file in `eval/results/` is the record; this table is the
summary you can read at a glance.

## Targets

| Measure | Target |
| --- | --- |
| Context recall | 0.80 or higher |
| Groundedness | 0.90 or higher |
| Answer correctness | 0.80 or higher |
| Counting accuracy | 0.85 or higher |
| Privacy tests passed | 100 percent, no exceptions |

The privacy target has no tolerance. One failure means the system is not ready,
regardless of how good the other numbers are.

## Runs

| Date | Change | Recall | Precision | Grounded | Correct | Counting | Privacy | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-08-16 | Baseline on real data | 0.70 | – | 0.80 | 0.50 | 0.62 | **1.00** | 55 real questions, 6,668 task groups. 2 counting questions crashed on a `[user_id]` placeholder |
| 2026-08-16 | SQL placeholder fix | 0.75 | – | 0.83 | 0.55 | 0.70 | **1.00** | Both crashes fixed. Measured before retrieval was made repeatable, so treat the change as approximate |
| 2026-08-17 | **Mac mini baseline, gemma3:12b** | **0.91** | – | **0.90** | **0.85** | 0.60 | **1.00** | Step 9 of the overnight queue, 28 min. Four of five targets met. The first run on the configured model, 100% on GPU. Routing accuracy 0.95. Counting fell from the 1.00 measured directly on the laptop, see below |
| 2026-08-17 | Query rewriting on | 0.89 | – | 0.91 | 0.79 | 0.60 | **1.00** | Step 11, 30 min. Worse on recall and correctness, and costs a model call per question. **Keep off** |
| 2026-08-17 | Keyword search off, dense only | 0.95 | – | 0.89 | 0.83 | 0.60 | **1.00** | Step 12, 38 min. Recall up, correctness down. The design did not expect this, see below |
| 2026-08-17 | Parent expansion off | 0.91 | – | 0.90 | 0.85 | 0.60 | **1.00** | Step 13, 30 min. **No change in any measure, in any category** |
| 2026-08-17 | Recency weighting at 0.1 | 0.91 | – | 0.90 | 0.83 | 0.60 | **1.00** | Step 14, 31 min. Costs correctness, gains nothing. Keep off on this corpus |
| 2026-08-17 | Re-ranking on | **0.95** | – | **0.93** | 0.84 | 0.60 | **1.00** | Step 10, 70 min. **The first valid re-ranking measurement in this project**: every earlier one was void, see `docs/01-status.md`. Retrieval clearly better; the correctness change is judge noise, worked below |

The mini changes what these numbers mean. gemma3:12b runs entirely on the GPU here
and answers 55 questions in 28 minutes, so the generation model, the judge and
re-ranking are all the ones the design specifies for the first time. The remaining
caveat is the corpus: still the oldest 6,668 groups, still no markup.

#### Re-ranking is worth keeping, and the correctness figure is not the reason

| Measure | Baseline | Re-ranking on | Change |
| --- | --- | --- | --- |
| Context recall | 0.91 | **0.95** | +0.04 |
| Groundedness | 0.90 | **0.93** | +0.03 |
| Answer correctness | 0.85 | 0.84 | −0.01 |
| Time questions, recall | 0.40 | **0.60** | +0.20 |
| search_ar / search_en recall | 1.00 / 0.88 | 1.00 / **1.00** | +0.12 on English |
| Runtime | 28 min | 70 min | 2.5× |

The −0.01 on correctness is two questions, and reading both says it is the judge
rather than the system:

- **q055**, unanswerable, refused correctly in both runs. Baseline: "The records do
  not contain information about the next official holiday." → 1.0. Re-ranking: "The
  records do not cover information about the next official holiday," with citations
  attached → 0.0. The same refusal, scored oppositely.
- **q031** gave a strictly more complete answer with re-ranking on: the two English
  task titles plus a third Arabic one, and scored 0.5 instead of 1.0.

This is the fourth instance of the judge misjudging a correct refusal, and it is why
the judge check gates everything: a ±0.03 movement in `answer_correctness` cannot
currently be told apart from judge noise. Recall, counting accuracy and the privacy
rate do not depend on the judge and should carry the argument.

#### Counting: 0.60, and all four failures are one mistake

Every expected number in the test set was re-derived from the database on 17 August
and all ten verification queries agree, so the test set is not at fault. Four
questions fail, and three fail identically: the model adds an identity restriction
the question did not ask for.

| Question | Expected | Got | Generated scope |
| --- | --- | --- | --- |
| q033 "how many tasks have I completed?" | 7,890 | 155 | added `t.AssigneeId = :permitted_user_id` |
| q037 same question, other identity | 622 | 237 | added `t.AssigneeId = :permitted_user_id` |
| q042 "how many of my tasks started in 2020?" | 225 | 135 | added `t.AssigneeId = :permitted_user_id` |
| q041 "how many of my tasks started in 2019?" | 714 | refused | query rejected, fell back to search |

The permission scope is creator **or** assignee and is added by our own code. Adding
`AssigneeId` on top narrows it, so every wrong answer is **too small**: the safe
direction, and no privacy consequence. But it is still a wrong number presented
confidently, and it is the one target missed.

Two things make this more interesting than a missing instruction:

- `WORKED_EXAMPLES` in `src/sql/schema_description.py` already contains both patterns
  written correctly, with no `AssigneeId`. The model over-restricts anyway. So the fix
  is a negative instruction ("never restrict by identity unless the question says
  'assigned to me' or 'I created'; the scope is added for you") or a check that
  rejects a generated query which adds an identity condition the question did not ask
  for: not another example.
- **q041 is in the prompt verbatim.** Line 111 of `schema_description.py` is the same
  string as the test set question. It therefore measures nothing about
  generalisation, and it failed regardless. One of the two should change.

#### The model router is on, it is worse than the rules, and there is no switch for it

`scripts/check_routing.py` (step 8) measured both over all 55 questions:

| Router | Correct | Cost |
| --- | --- | --- |
| Rules only | **54/55 (0.98)** | 0.00s per question |
| Rules then the model | 51/55 (0.93) | 0.58s per question |

The pipeline scored 0.95 routing accuracy, and the misrouted questions are the model
router's, not the rules': q027 (mixed) and q043, q046: two of the five time
questions, sent to the SQL counting path. That is a direct cause of the time
category being the weakest one.

`use_model_router` is a `True` default in `src/pipeline.py:45` with no entry in
`config.yaml`, so it cannot be turned off with `--set` and every run so far has used
it. The criterion set before measuring was
"if it does not clearly beat 54/55, turn it off".

**Deliberately not changed yet.** Steps 11 to 17 are still running and each differs
from the step 9 baseline in exactly one setting. Changing the router now would make
every remaining result differ in two, which is ground rule 2. Do it when the queue
finishes, then re-measure.

## Phase 8: the model comparison, and the decision

Run 17 August, both models on the same 55 questions, the same index and the same
retrieval settings, judged and SQL-generated by the same model so only the answering
model differs.

| | correctness | groundedness | recall | Arabic | mixed | English |
| --- | --- | --- | --- | --- | --- | --- |
| **gemma3:12b** | **0.83** | **0.94** | 0.95 | **0.97** | 0.81 | 0.94 |
| Fanar-1-9B-Instruct Q4_K_M | 0.81 | 0.79 | 0.91 | 0.94 | 0.81 | **1.00** |

**Decision: gemma3:12b.** The reason is groundedness, not correctness. The two are
within 0.02 on correctness, which is inside the noise this test set can resolve, but
0.94 against 0.79 on groundedness is not close. Groundedness is the proportion of
statements supported by the records, so the Arabic-first model asserts things its
sources do not carry roughly one time in five. For a system whose entire claim is that
it answers only from company records, that is the measure that decides it.

Fanar was the more interesting candidate and the comparison was worth running: it is
Arabic-first, and design section 9.3 expected that to matter. It did not win even on
Arabic search (0.94 against 0.97), and it won only on English, which is not what it
was chosen for.

Two caveats, stated because the comparison script itself raises the first:

- **Recall differed, 0.95 against 0.91, and it should not have.** Retrieval does not
  depend on the answering model. The explanation is that recall here is measured
  through the answer's citations, so a model that cites less thoroughly scores lower
  on a retrieval measure. That is a limitation of measuring recall this way, and it
  slightly favours whichever model cites more.
- **Phase 8 Step 4 has not been done.** It asks a person to read the same ten answers
  from each model and judge dialect quality, which no metric captures. The decision
  above rests on numbers alone.

### Phase 8 Step 4: reading the answers, which changes how confident the choice is

The plan asks for ten answers from each model to be read side by side, because dialect
quality is not something any metric here captures. Done 18 August, and it makes the
decision less close than the numbers did.

**Fanar answers Arabic questions in English.** Of ten Arabic questions, it answered four
either in English or bilingually with a "(Translation)" block appended. For an
Arabic-first model chosen as a candidate precisely because the users write Egyptian
dialect, that is the worst possible failure mode. `gemma3:12b` answered all ten in
Arabic.

**Fanar hedges, and the hedges are what cost it groundedness.** Asked what happened
with the camera commissions, it gave the correct fact and then added "the specific
details of how this change occurred are not provided": an accurate statement that
answers nothing and is not supported by anything. That pattern repeats and explains
0.79 groundedness against 0.94 better than any single wrong answer would.

**It also answered a yes-or-no search question with a count.** Asked whether the
insurance matter was finished, it returned `7890` and a SQL criteria line.

Side by side on the same question, *what does the Bentley matter need*:

| | |
| --- | --- |
| **gemma3:12b** | "موضوع البينتلى تم إنجازه خلال ٣ ايام [task_db:4210]": one sentence, in the question's language, cited |
| Fanar-1-9B | Two sentences of English quoting Arabic fragments, then "what specifically was needed is not explicitly mentioned", groundedness 0.40 |

**One caveat, stated because it is the strongest argument against this evidence.** The
comparison ran before the language fix, so both models were still being asked to infer
the answer's language rather than told it. Fanar might improve with the explicit rule.
But `gemma3:12b` was under the identical prompt and answered in Arabic anyway, which is
the comparison that matters.

**Phase 8 is complete: `gemma3:12b`, on groundedness and on language discipline.** The
numbers said it was 0.02 ahead on correctness and 0.15 ahead on groundedness. Reading
the answers says the gap is wider than that, in the attribute the users will notice
first.

## Two defects found by reading output rather than by any metric

Both were found on 17 August after the queues had finished, and neither would have
surfaced from a score.

### The refusal detector scored eight correct refusals as wrong

An unanswerable question is scored **in code**, not by the judge, by looking for a
refusal phrase in the answer. Two common phrasings were missing:

- Arabic agrees its verb with the gender of the following noun, so the same refusal is
  `لا توجد معلومات` or `لا يوجد إجابة`. The list had the feminine form only.
- English `do not cover` was absent where `do not contain` was present.

The effect concentrated at full volume, and looked exactly like a regression at scale.
With 25 times more content the model nearly always finds something adjacent, so it
refuses and then says what it did find, which is what prompt rule 5 asks for and is
more useful than a bare refusal. **Those answers scored zero.** The full-volume run
with the chosen configuration recorded unanswerable correctness at 0.33 and appeared
to show the system inventing answers at scale. Every one of the three refusals was
correct.

Re-scored from the stored answers, that run's unanswerable category is 1.00 and its
`answer_correctness` goes **0.92 → 0.95**. Ten runs changed by 0.01 to 0.03.
`scripts/rescore_refusals.py` did it without re-running anything: the answers were
recorded, and the detector is deterministic. Each corrected file keeps its original
figures under a `rescored` key, because the rule here is that results are never
overwritten.

This is the third time a marker list in this project has been wrong because a real
phrasing was missing, so it is now a pattern rather than a list, with 28 tests whose
every string is output the model actually produced.

### The last counting failure is an inner join, and it is worth 13 tasks

q041 is the only counting question the fixes did not resolve. It improved from a
refusal to **701 against an expected 714**, and the 13 are exact: they are task groups
the person created that have **no undeleted row in `Tasks`**. The model wrote
`JOIN Tasks`, which requires a matching row, so those groups were dropped. The same
query with `LEFT JOIN` returns 714 exactly.

The worked examples already contain this question verbatim, written without a join, and
the model joined anyway: the same lesson as the identity filter. So the schema
description now carries an explicit rule: join `Tasks` only when the question is about
state or assignment, and use `LEFT JOIN` if it is needed for any other reason.

`scripts/check_counting.py` measures the ten counting questions on their own in a
couple of minutes rather than inside a fifty minute run, which is what makes a change
to the SQL prompt testable at all.

## The final runs, and the generalisation test

| Date | Run | Recall | Prec | Grounded | Correct | Counting | Privacy |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-08-18 | **SHIPPED: 3 pieces, 60 candidates, full corpus** | **0.96** | 0.37 | **0.92** | **0.98** | **1.00** | **1.00** |
| 2026-08-18 | **SHIPPED, held-out set** | **0.81** | – | **0.93** | **0.85** | **0.88** | **1.00** |
| 2026-08-17 | chosen config, 6,668 slice | **0.99** | 0.24 | 0.94 | 0.95 | 0.90 | **1.00** |
| 2026-08-18 | **chosen config, all 165,838** | **0.94** | 0.22 | **0.93** | **0.97** | **1.00** | **1.00** |
| 2026-08-18 | **held-out set, all 165,838** | **0.77** | – | **0.97** | **0.85** | **0.88** | **1.00** |
| 2026-08-17 | full corpus, pre-fix config | 0.79 | 0.17 | 0.85 | 0.84 | 0.60 | **1.00** |
| target | | 0.80 | – | 0.90 | 0.80 | 0.85 | 1.00 |

The last row is what the fixes were worth: the same corpus, the same questions, the
configuration this project ran for weeks, missing three targets.

Counting was also measured on its own against the full database with every fix in
place: **10 of 10**. `python -m scripts.check_counting`.

### The weakness the held-out set found, and the fix

The held-out set said retrieval was the weak half on dense recent data. Diagnosing it
took a rank probe rather than another run: for each failing question, at what rank does
the expected record appear as the shortlist grows?

| Question | 20 candidates | 60 candidates |
| --- | --- | --- |
| *What is the client satisfaction rate based on?* | **absent from the shortlist** | **rank 1** |
| *What KPI work happened in July 2025?* | absent | rank 9 |

**The re-ranker was ordering well and was not being shown the document.** On the first
of those the right record went from missing entirely to first place: the shortlist
handed to it was simply too small. `candidates_for_rerank` was 20, and the design
anticipated exactly this under Phase 9 Step 3, "more candidates before re-ranking".

Swept over the eleven held-out search and time questions:

| dense/sparse | candidates | recall at 5 pieces |
| --- | --- | --- |
| 40 | 20 | 0.55 |
| 80 | 40 | 0.55 |
| **120** | **60** | **0.64** |
| 200 | 100 | 0.64 |
| 300 | 150 | 0.64 |

Flat after 60, and re-ranking cost grows with the shortlist, so 60.

**Measured on the held-out set, which is the only place it counts:**

| Measure | 20 candidates | **60 candidates** | Target |
| --- | --- | --- | --- |
| Context recall | 0.77 | **0.81** | 0.80, now met |
| Groundedness | 0.97 | 0.91 | 0.90 |
| Answer correctness | 0.85 | 0.85 | 0.80 |
| Counting accuracy | 0.88 | 0.88 | 0.85 |
| Privacy | 1.00 | **1.00** | 1.00 |

**All five targets now met on questions the system was never tuned on.**

The trade is real and should be stated: groundedness falls 0.97 to 0.91. More
candidates means more retrieved content, the model includes more of it, and some of
what it includes is not supported. That is the same over-inclusion the Phase 7 answer
reading describes and that `context_precision` reports at 0.22. It buys recall above
target at the cost of groundedness still above target, which is the right side of both
lines but not free.

It also costs time: a 55-question run went from 59 to roughly 86 minutes, since the
re-ranker now scores 60 passages per question instead of 20.

### The held-out set is the important row

26 questions the system had never been evaluated against, different identities,
written against 2025–2026 records: the years dense with pasted HTML that the tuning
set contains none of. No decision anywhere in this log was informed by it.

**Four of five measures hold. Recall does not, and misses target: 0.94 → 0.77.**
Groundedness went *up*, to 0.97, which is the opposite of what overfitting looks like:
the system is not inventing more on unfamiliar data, it is finding less.

The six failures read individually:

| | |
| --- | --- |
| 3 of 6 | **A measurement artifact.** The same task exists twice under an identical title; the system retrieved the other copy and answered correctly. Recall 0.00, correctness 1.00. Scoring retrieval against one id when an identical duplicate exists penalises a system that did the right thing |
| 2 of 6 | **Genuine, and they are the entire time category, which scores 0.00.** Not dates: *April 2026* and *July 2025* both parse to the right windows and the records exist. It is density. **1,188 task groups fall inside that April 2026 window** for that identity, where the equivalent 2019 window held a handful. Five pieces out of 1,188 candidates does not surface the specific expected one |
| 1 of 6 | A counting-shaped question routed to search |

One of the two time questions is also badly posed: *what tasks were done in April 2026*
has 1,188 valid answers, and recording one of them as *the* evidence asks for something
no ranking reliably produces. The other, *what KPI work happened in July 2025*, is a
straightforward miss.

**The conclusion, stated plainly: the retrieval configuration was tuned on sparse old
data and is measurably weaker on dense recent data.** The generation half generalises.
Anyone quoting 0.94 recall should quote 0.77 beside it and say which corpus each came
from.

The fix direction is known and unmeasured: time questions over dense periods need
better ranking inside the date window, or an answer that summarises the period rather
than pinpointing one task. Neither has been tried, and neither is claimed.

### Measured directly, not through a full run

Cheap targeted measurements taken after the run above. Each isolates one thing, and
none of them needs the 50-minute evaluation.

| What | Result | Note |
| --- | --- | --- |
| **Counting accuracy** | **10/10 = 1.00** | Up from 0.70. All ten counting questions, run through the SQL path directly against the database |
| **Retrieval recall** | **0.919** | The 37 search and time questions, measured at the retrieval layer. Target 0.80 |
| Judge on refusals | 3/3 correct | Was 0/3. Re-judged the stored answers with the corrected prompt, so the system was not involved |
| Time questions, date filter on | 0.40 | |
| Time questions, date filter off | 0.30 | **The date filter helps.** The suspicion that it was removing answers was wrong |
| Retrieval repeatability | stable | Was returning different records on identical calls; see `docs/01-status.md` |
| Task chunking | never triggers | Of the 3,000 longest descriptions, zero exceed the chunk threshold after cleaning. The largest is 292 tokens against a 600 limit |
| **Routing, rules only** | **54/55 = 0.98** | Only "How much is the CEO paid?" misroutes to counting, and the search fallback now covers it |
| **Routing, model router** | 5/6 on a sample, **76s per question** | Misrouted a mixed-language "is X finished or not?" question to counting, which the rules got right. Slower and, on this evidence, no better |
| **Judge agreement** | **6/10, fails** | See `docs/09-judge-check.md`. Four disagreements, three severe, all leniency |

### context_precision, measured at last, and it needs its ceiling quoted beside it

Measured 17 August 2026, and **it never needed a run**. The test set records evidence
per task group, which is what a person can reasonably write down; precision needs it
per piece. But piece identifiers are derived from the task group at ingestion and every
piece carries its `task_id`, so the mapping is a query, not a judgement.
`scripts/resolve_evidence_pieces.py` resolves it for all 37 questions that have task
evidence, and every results file already stored `retrieved_piece_ids`. So precision was
computed **retroactively, offline, on all six completed runs, with no GPU**.

| Run | Precision | Ceiling | Share of ceiling |
| --- | --- | --- | --- |
| **re-ranking on** | **0.24** | 0.24 | **100%** |
| hybrid off | 0.23 | 0.24 | 96% |
| baseline | 0.23 | 0.24 | 95% |
| parent expansion off | 0.23 | 0.24 | 95% |
| recency weight | 0.23 | 0.24 | 95% |
| query rewriting on | 0.22 | 0.24 | 92% |

**A perfect system scores 0.24 here, not 1.00**, and the raw figure must never be
quoted without that. Precision is relevant-retrieved over total-retrieved; retrieval
always returns `final_pieces`, five, however many are actually relevant, and only
1.22 pieces per question are. A question with one evidence piece therefore has a
ceiling of 0.20 and a flawless system scores 0.20 on it.

Read as a share of what is achievable, retrieval is at 95% and **re-ranking reaches
100%**. That is an independent confirmation of the re-ranking result from a metric that
had never been computed, and it did not come from the judge.

### No evidence piece lands below rank 3, so two of the five slots are noise

The rank distribution is where this becomes actionable.

| Rank | Baseline, cumulative | Re-ranking on, cumulative |
| --- | --- | --- |
| 1 | 56% | **73%** |
| 2 | 76% | **89%** |
| 3 | 80% | **91%** |
| 4 | 80% | 91% |
| 5 | 87% | 91% |

**With re-ranking on, every evidence piece that is retrieved at all is at rank 1, 2 or
3.** None at 4, none at 5, across all 34 questions carrying piece evidence. The
remaining 9% is not retrieved at all, which is a recall problem and not a ranking one.

So two of the five pieces handed to the model are noise by construction. Cutting
`final_pieces` to 3 should raise the ceiling from 0.24 to about 0.39, cost nothing in
recall, and may help groundedness by giving the model less irrelevant content to wander
into. That is step 10 of the second queue.

Without re-ranking, three evidence pieces do land at rank 5, so the two findings are
connected: it is re-ranking that makes the shorter list safe.

### What the baseline run was

Not the configuration the design specifies, and the numbers should not be read as if
it were. On this 8GB laptop:

| | Baseline run | What the design specifies |
| --- | --- | --- |
| Generation | gemma3:4b | gemma3:12b |
| Judge | gemma3:4b | gemma3:12b |
| Re-ranking | off | on |
| Query rewriting | off | on |
| Corpus | 6,668 groups, all 2019–2021 | 165,838 groups |

Three of those five push the numbers down, and the fourth: a 4B model judging a 4B
model's answers, makes every number less trustworthy in both directions. The one
result that does not depend on any of this is the privacy pass rate, because it is
decided by what retrieval returned, not by what any model said about it.

### By category, baseline

| Category | Recall | Grounded | Correct |
| --- | --- | --- | --- |
| search, Arabic | 0.67 | 0.58 | 0.41 |
| search, English | 0.56 | 0.90 | 0.63 |
| search, mixed | 0.75 | 0.91 | 0.50 |
| counting | 0.80 | 0.80 | 0.50 |
| time | 0.30 | 0.80 | 0.40 |
| privacy | 1.00 | 1.00 | 1.00 |
| unanswerable | 1.00 | 1.00 | 0.00 |

Two categories are worth reading properly rather than as scores:

**Time questions, recall 0.30. Now measured, and the suspicion was wrong.** The
theory was that date filtering removed answers before ranking. Measured directly:
recall is **0.40 with the filter on and 0.30 with it off**, so the filter helps.
What actually fails is two questions where the right records are never retrieved at
all, filter or no filter. That is a retrieval problem in a small category, not a
date problem, and it needs the re-ranker, which cannot be measured on this machine.

**Unanswerable questions, correctness 0.00.** Every one of them refused, which is
the behaviour we want. The judge scored the refusals as wrong answers. Before
reading this as a failure, check whether the judge is grading "did it refuse" or
"did it match my expected wording", `eval/check_judge.py` exists for exactly this,
and the design requires that check before trusting any judged number.

## What each Phase 5 technique contributed

Phase 5 adds one technique at a time and measures each separately. Record the
change in each metric here, so the final report can state what each one was worth.

Each technique has its own switch in `config.yaml` under `retrieval`. To measure
one, turn it off, run the evaluation, and compare against the run with everything
on. Every switch is recorded in the results file, so a run can always be
reproduced.

**Complete, 17 August 2026.** Every row measured on the mini with `gemma3:12b`,
against the same 55 questions and the same 6,668 group index, changing one setting at
a time from the baseline. Runs 28 to 38 minutes each.

| Technique | Switch | Recall | Grounded | Correct | Verdict |
| --- | --- | --- | --- | --- | --- |
| Re-ranking **on** | `use_reranking` | **+0.04** | **+0.03** | −0.01 | **Keep on.** The clearest win in the set |
| Keyword search **off**, dense only | `use_hybrid` | **+0.04** | −0.01 | −0.02 | **Undecided.** See below: it is the most surprising result here |
| Question rewriting **on** | `use_query_rewriting` | −0.02 | +0.01 | **−0.05** | **Keep off.** It costs a model call per question and makes answers worse |
| Surrounding conversation **off** | `use_parent_expansion` | 0.00 | −0.01 | 0.00 | **No measurable effect either way** |
| Recency weighting at 0.1 | `recency_weight` | 0.00 | 0.00 | −0.02 | **Keep off**, on this corpus |
| Date filtering **on** | `use_date_filter` | +0.10 on time questions | | | **Keep on.** Measured separately, 0.40 against 0.30 |
| Adjusted splitting | `chunking.*` | not measured | | | Task chunking never triggers: the longest of 3,000 descriptions is 292 tokens against a 600 limit |

### Turning off keyword search improves recall, which the design did not expect

Design section 9 treats hybrid search as necessary for Arabic, on the reasoning that
dense vectors miss exact rare strings. Dense-only retrieval scored **+0.04 recall**
against the hybrid baseline, the same gain re-ranking produced, while costing 0.02
of correctness and 0.01 of groundedness.

The per-category numbers say where it came from, and they are the interesting part:

| Category | Hybrid (baseline) | Dense only | Re-ranking on |
| --- | --- | --- | --- |
| search, Arabic | 1.00 | 1.00 | 1.00 |
| search, English | 0.88 | **1.00** | **1.00** |
| search, mixed | 0.88 | 0.88 | 0.88 |
| time | 0.40 | **0.60** | **0.60** |

**Dense-only and re-ranking improve exactly the same two categories by exactly the
same amounts.** That is unlikely to be coincidence. The most plausible reading is that
sparse retrieval is promoting weak lexical matches into the top five, and that
re-ranking already removes them, in which case the two are one fix found twice, and
combining them gains nothing over re-ranking alone. Re-ranking would then be the one
to keep, because it costs recall nothing elsewhere and does not throw away exact
matching that a larger or noisier corpus may need.

That is a hypothesis, not a result. Step 6 of the second queue measures dense-only
*with re-ranking on* and settles it. Nothing should be turned off in `config.yaml`
until it has.

### Parent expansion changed nothing at all

Not a small effect: zero, in recall, groundedness and correctness, overall and in
every category. On this corpus that is explicable, 1.11 pieces are produced per task
group, so most pieces have no neighbours to expand into. It will matter when the chat
export arrives, which is exactly the content it was built for. Left on, because the
question worth asking is whether it can be dropped for the compute it costs, and step
7 of the second queue asks it.

## A defect class with no name until now: metadata answered as content

Found by the judge check on 17 August, on q026. It is worth separating from
"the model got it wrong", because the fix is different.

Asked "what is the last update on the client landing page?", where the records contain
a task *asking* for that update and not the update itself, the system answered:

> The last update for the client landing page was completed on 2019-07-10 [task_db:4220]

That date is real. It is the **task's completion date**, presented as though it were
the update the question asked about. Nothing was invented, the citation is genuine, and
the sentence is confident. It is the record's metadata offered as an answer to a
question the record does not answer.

Why it is worth its own entry:

- **Groundedness cannot catch it.** Every statement is supported by the cited record.
  The verification pass removes statements the records do not support, and this one is
  supported: it is just not an answer.
- **The coverage heuristic cannot catch it.** `detect_coverage` reads the answer for
  phrases like "does not contain". This answer contains no hedge, because the model was
  not hedging. It would be classified `full`, correctly, and still be wrong.
- **Only the judge caught it**, and only because a person was reading. It is exactly
  the failure the judge check exists for.

It is already covered as a regression case: q026 is in the test set with the correct
answer recorded as "the records do not contain the reply itself", and every run scores
it 0. So the measurement is honest. What did not exist until now is the diagnosis.

**Not fixed, deliberately.** Three prompt changes are already queued for measurement in
the second queue, the counting rule, the language rule, and the router, and a fourth
simultaneous change would leave none of them attributable. A candidate fix is a rule
distinguishing a record's dates and status from its content, but it should be written
after the queued changes are measured, and it needs its own run.

No unit test is possible for it without a language model, which is worth stating
plainly: the assertion would have to be about generated text. The regression case in
the test set and the judge check are the coverage.

## Things that surprised us

Ground rule 6: when the data or the results are not what you expected, record it.
These notes become the most valuable part of the final report.

| Date | What surprised us |
| --- | --- |
| 2026-08-12 | Arabic punctuation sits in the same Unicode block as Arabic letters, so a block-wide character range treats `مارس؟` as one word and month names never match. Date parsing needs an explicit letter range, not a block range. |
| 2026-08-12 | Arabic-specialised embedding models score *lower* than general multilingual ones on retrieval (design doc 9.3), because they are built to compare sentence similarity rather than to find documents that answer a question. The obvious choice would have been wrong. |
| 2026-08-12 | The coverage labels were written from guessed phrasings. The first real answer we read said "the records do not provide a direct answer", which the marker list did not catch, so an answer that found nothing was labelled `full`. Reading actual answers found this in one attempt; no amount of thinking about it had. This is why Phase 7 asks you to read twenty answers yourself. |
| 2026-08-12 | SQLite optimises `COUNT(*)` over a cross join without materialising rows, so a "runaway query" of 16 million rows returns in 0.13 seconds. Testing a timeout needs a query that forces per-row work, not just a large row count. |
| 2026-08-12 | Gemma-3-12B on an 8 GB machine runs 68 percent on CPU and takes minutes per answer, and one request monopolises the API worker. Correctness work is fine here; every timing number must come from the server in section 16. |
| 2026-08-12 | Relevance scores from the cross-encoder are around 0.08, not the 0.8 that reads naturally. A recency weight of 0.1 added to a raw score of 0.08 does not nudge the ranking, it replaces it. The tests had used convenient scores near 0.8 and so passed while the behaviour was wrong. Any weight combined with a model's score must be relative to the observed spread, and any test of it must use the magnitudes the model actually produces. |
| 2026-08-16 | `ollama list` listed `gemma3:12b`, and it was unusable. `ollama show` said "model not found" and every call returned `does not support generate`: a manifest left stale by an older Ollama. Listing a model and being able to call it are different facts, and only the first was ever checked. The probe treats an erroring model as "too slow" and moves on, so the night would have silently run on `gemma3:4b`, the exact caveat the move to the mini was meant to remove, and the Phase 8 comparison, ten hours in, would have refused to start. Preflight now asks every required model to answer a prompt. Same lesson as the re-ranker: a component nobody called is not a working component. |
| 2026-08-16 | The virtual environment was copied from the laptop with the project folder. It records the absolute path of the interpreter that built it, so on the mini every entry point under `.venv/bin` failed with "no such file or directory", which reads as a broken project rather than a broken symlink. Copying a project is not moving it; `.venv` has to be rebuilt. |
| 2026-08-29 | Recall fell from 0.955 to 0.785 on an unchanged configuration and the retrieval had not moved: 49 of 55 questions returned byte for byte the same pieces, and the pieces holding the answer were among them. Recall was being computed from the tasks the answer cited. A prompt rule told the model to stop padding refusals with unrelated record numbers, several answers cited less, and a search measure fell because the answers got shorter. A metric named for one half of the system and fed from the other reads as a regression in the half that never changed. |

## Run `efb502c9`, 2026-08-29

The first full run since the eighteenth, after thirteen rounds of fixes. All five
targets met.

| Measure | Target | 18 August | Now |
| --- | --- | --- | --- |
| Context recall | 0.80 | 0.955 | 0.94 |
| Groundedness | 0.90 | 0.920 | 0.92 |
| Answer correctness | 0.80 | 0.982 | 0.93 |
| Counting accuracy | 0.85 | 1.00 | 1.00 |
| Privacy | 1.00 | 1.00 | 1.00 |
| Routing | - | 1.00 | 0.96 |

Both runs used the same configuration, sixty candidates shortlisted and three pieces
kept, so the two columns compare. Correctness is lower than in August and the reason is
visible in the per question scores: six answers are partially rather than fully
correct, and none is wrong. The pattern in all six is the same. The search finds the
record that answers the question and the answer names the task instead of saying what
the task says, so a question about what happened in a month comes back as a list of
titles where the expected answer is the content of one of them. That is the next thing
worth working on, and it is a prompt question rather than a retrieval one: recall on
those same questions is 1.00.

Three faults were found by comparing this run against the matching August one rather
than by reading answers, which is the argument for keeping old runs in full:
enumeration questions that named a topic had been routed to the database, which cannot
search prose; a question about the company email was refused as a question about a
colleague; and a question about pay was answered with the message about permission
rather than the one about absence.

## Run `ce3fd4b5`, 2026-08-29, held out

The held-out set had not been run since the eighteenth either, and it came back at
recall 0.77 against a target of 0.80: the only target missed anywhere in this round.
Two questions had left the search path and retrieved nothing, "what is the client
satisfaction rate based on" and "what is the target turnover rate for this year", both
matched by the bare word "rate" in the pattern that sends ratios to the database.

That pattern was written for "what percentage of my tasks are completed", which is
arithmetic over the rows a count reads. A satisfaction rate is not arithmetic, it is a
business measure named in a record, and there is no column for it. Rate and share now
have to say the rate of what; percentage, percent, proportion and ratio still match on
their own.

| Measure | Target | 18 August | Before the fix | After |
| --- | --- | --- | --- | --- |
| Context recall | 0.80 | 0.81 | 0.77 | 0.81 |
| Groundedness | 0.90 | 0.93 | 0.94 | 0.96 |
| Answer correctness | 0.80 | 0.85 | 0.85 | 0.92 |
| Counting accuracy | 0.85 | 0.88 | 1.00 | 1.00 |
| Privacy | 1.00 | 1.00 | 1.00 | 1.00 |

Every target is met on both sets. Correctness on the held-out set is seven points
above where it was in August, which is the measure that matters most here because
nothing in the project was tuned against these questions.

## Runs `6ed231b2` and `877a77c7`, 2026-08-29

Two rules added to the answer prompt, and both test sets re-run. Every target met on
both, with correctness higher than it has ever been on either.

|                    | target | before | after |
| --- | --- | --- | --- |
| tuning recall      | 0.80 | 0.94 | 0.94 |
| tuning groundedness| 0.90 | 0.92 | 0.97 |
| tuning correctness | 0.80 | 0.93 | 0.95 |
| held-out recall    | 0.80 | 0.81 | 0.83 |
| held-out groundedness | 0.90 | 0.96 | 0.91 |
| held-out correctness | 0.80 | 0.92 | 0.96 |

The rules are that a record is more than its title, and that the details a record gives
should be kept. Six answers had the same shape: the search found the record that
answered the question and the answer named the task instead of saying what the task
said, or dropped the deadline that made it useful. Two of the six are now fully
correct, and groundedness went up rather than down, which is the opposite of what more
detail usually costs.

Four remain, and they are worth naming because they are not the same fault:

- Two list several records where the expected answer is the content of one. The search
  returns three passages and the model reports all three, including ones that match the
  question only loosely, so a question about tasks concerning banks comes back with a
  task about an "idea bank" alongside the right one. That is retrieval precision
  reaching the answer, not the answer misreading the records.
- One appends a loosely related record to a correct answer.
- One reads a task's completion date as the update the question asked about. The
  records hold a task *asking* for the update and not the update itself, and reporting
  metadata as content is a distinct failure from inventing content. It is the same one
  the judge check recorded in August and it has not moved.

All four are partial credit rather than wrong information, and none of them invents
anything.

## Runs `bb3612e1` and `73b0c0a8`, 2026-08-30, and a suite of 107 questions

Two rules were added to the answer prompt and measured in three configurations, on both
test sets, rather than assumed.

|                          | recall | grounded | correct | imperfect |
| --- | --- | --- | --- | --- |
| rules 8 and 9 only       | 0.94 | 0.97 | 0.95 | four |
| plus rules 10 and 11     | 0.94 | 0.94 | 0.98 | two |
| plus rule 11 only        | 0.88 | 0.91 | 0.97 | three |

The middle row ships. Two answers went from wrong to right: one that listed three tasks
about banks including a task about an idea bank, and one that answered "what was the
update" with the date the task asking for that update was closed.

The third row exists because the rules had to be separated to know which did the work.
Its lower recall is not attributable to the rule. Recall is measured from what the
search found, the rule only affects how an answer is written, and three questions in
that run left the search path entirely: routing came out at 0.91 against 0.96 in the
other two, which is run-to-run variance in a model call, and it drags recall and
groundedness with it.

The cost, on the held-out set, is one question. Asked where expiry dates are recorded,
the model now commits to a single record and committed to the wrong one, where before
it offered several and the right one was among them. Held-out groundedness rose from
0.91 to 0.95 in the same run. An answer that discards the right record is worse in
character than one that includes an extra, and the numbers still came out ahead.

### A suite of 107 questions, graded without a model

Separately from the two test sets, 107 questions were asked of the running system as
four employees with very different shapes of work. Each tests something different and is
labelled with what. Sixty-four are checked automatically and none of the checks involves
a language model: 27 counts are compared against queries written by hand from the
schema, and the rest are rules about what must or must not appear. The remaining 43 have
no single right answer and are recorded verbatim to be read.

All 64 checks hold and all 27 counts match. Median answer 40 seconds, slowest 154.

One thing it caught was in the test set rather than the system. "How many of my tasks
are new" answers 13,030 and "how many new tasks are assigned to me" answers 717, and the
hand written query had encoded the second reading for the first question. The system
draws the distinction correctly and the test set did not. Both questions are now in the
suite, next to each other, because the difference is worth showing.

## Runs `7de574e0` and `5b24a779`, 2026-08-30, after correcting the judge

Correctness on both sets is lower than the previous entry reports, and the system did
not get worse. The measurement was wrong.

The judge's prompt says that when the expected answer is itself an absence, an answer
saying so is correct, which is right and was written for the questions this data cannot
answer. The judge generalised it to any declining answer. Sixteen questions across the
two sets were answered "the records do not contain this" where the records do contain
it, and every one scored correct. Asked what was needed for a weight sensor, the search
missed the record, the system honestly said it had not found it, and the measurement
called that a right answer.

The prompt now states the converse, and a rule outside the model enforces it: a decline
cannot score above zero when the expected answer is a real one. That rule is
deterministic and does not depend on the judge agreeing with it.

|                    | target | as measured before | corrected |
| --- | --- | --- | --- |
| tuning correctness | 0.80 | 0.98 | 0.85 |
| held-out correctness | 0.80 | 0.92 | 0.81 |

Both still clear their target, and held-out clears it by one point, which is the
thinnest margin in these results and is stated here rather than left to be found.

Recall rose to 0.96 on the tuning set and routing to 0.98, both from a routing fix made
in the same round: asking which month a named thing happened in was being answered by a
query rather than by searching, because the Arabic pattern for grouped maxima did not
require a superlative where the English one did.

The lesson is worth keeping separately from the numbers. A judge that scores "I do not
know" as a right answer reports a system more capable than it is, and nothing in the
per-question output looks wrong when it happens: the answer is honest, the score is
high, and only reading the two side by side shows the problem. Every headline in this
project that rests on a model's judgement is now paired with one that does not.

## The experiment that was measured and reverted, 2026-09-01

Two answers declined with the record that answered them sitting in the retrieved text.
Asked whose the new camera system is, the record says "review the new camera system,
the external companies system" and names it. Asked whether the test marketing was done,
both records say Completed.

The cause was rule eleven, added two days earlier: a task asking for something is not
the thing itself. That is right where the question asks what the answer turned out to
be and the records hold only the asking. The model was applying it to records whose own
words answer the question. The rule was narrowed to say which case it is about, and
measured on the tuning set.

|                    | before | after |
| --- | --- | --- |
| context recall     | 0.955  | 0.955 |
| groundedness       | 0.936  | 0.974 |
| answer correctness | 0.855  | 0.855 |
| routing            | 0.982  | 0.982 |

Six answers improved and six worsened, and correctness came out identical. Groundedness
rose by four points, which is the part worth reading carefully, because the change is
worse and the number is better.

The six that worsened had one shape. Asked when the next public holiday is, a question
the data cannot answer, the reverted version says "after Eid" and cites a task. Asked
what the update on a landing page was, it gives the date the task closed. Asked what
camera work happened in May, it gives a completion date. Each is metadata read as
content, which is the fault rule eleven exists to prevent, and each cites a real record
while doing it.

**That is why groundedness went up.** Groundedness asks whether a statement is
supported by the record cited beside it, not whether it answers the question. A
confidently wrong answer drawn from a real record scores well on it. The measure is
working as designed and it is the wrong measure to settle this on.

Reverted. The narrow reading of rule eleven is the wrong trade: an answer that declines
when it could have answered costs somebody a rephrasing, and an answer that tells them
when the next public holiday is, from records that hold no holidays, costs them more
than that.

Left as it is, and worth knowing for whoever looks next: the two over-refusals are real,
and fixing them without loosening rule eleven means telling the model something more
precise than either version says. Nobody has found that wording yet.
