# The judge check, Phase 3 Step 4

## The 12B judge passes. Run 17 August 2026 — this supersedes everything below

Against `eval/results/2026-08-17-mini-baseline.json`, ten answers sampled with seed 0,
judged by `gemma3:12b`. One was skipped, so nine were scored.

**Agreement: 9 of 9.** The session printed 8 of 9 because one keystroke was corrected
immediately afterwards — on q026 the scorer entered 1 and meant 0, which is the score
the judge gave. Recorded honestly here because it is the difference between "passes"
and "passes with one disagreement", and the raw session output says the latter.

| | 4B judge, 16 August | **12B judge, 17 August** |
| --- | --- | --- |
| Agreement | 6 of 10 | **9 of 9** |
| Disagreements | 4, three of them severe | **none** |
| Direction | every one too lenient | – |
| Verdict | **fails** | **passes** |

The plan's threshold is that disagreement on more than two or three of ten means the
numbers cannot be trusted. Zero disagreements clears it.

### What this releases

`answer_correctness` **0.85** and `groundedness` **0.90** can now be quoted without
the caveat that has sat beside them since the first run. Both are above target. The
caveat was never decoration: with a 4B judge the real correctness was known to be
*lower* than recorded, and by an unknown amount.

Two limits on how far to carry it. Nine answers is a small sample, and it checks the
judge against **one** run — if a later configuration changes the answers materially,
the check is worth repeating on the run being quoted. And a judge that agrees on nine
straightforward cases has not been shown to agree on hard ones.

### The judge caught two real defects, and was right both times

Worth recording, because on 16 August the failures ran the other way — the judge
scoring wrong answers as correct.

- **q026**, "what is the last update on the mismon landing page?" The records do not
  contain the answer. The system replied "The last update for the mismon landing page
  was completed on 2019-07-10", which is the **task's completion date presented as
  though it were the update**. The judge scored it 0. That is a distinct failure from
  inventing content: reading a record's metadata as an answer to a question the record
  does not answer. It is not covered by any test.
- **q027**, "is the 3d max render finished or not?" — a search question that came back
  as `7890` with a SQL criteria line attached. Scored 0. This is the model router
  misrouting to the counting path, which is now measured at 51/55 against the rules'
  54/55 and switched off in `config.yaml`. The same question appeared in the 16 August
  check, where it was scored **1.0** by the 4B judge.

### What is still true from the 16 August run

The two bugs it found are still the two bugs it found, and the note on the refusal
rule still applies: a rule a larger model applies correctly does not need rewriting
for a smaller one that will not be used in production. The 12B judge handled the
refusal case correctly here.

---

## The earlier run, kept for the record: the 4B judge failed

Run 16 August 2026 against `eval/results/2026-08-16-sql-placeholder-fix.json`, on ten
answers sampled with seed 0, re-judged with the current prompt.

## Verdict: the judge fails. Correctness figures cannot be trusted yet

The plan's own threshold is that disagreement on more than two or three of ten means
the numbers cannot be trusted. **Four of ten disagreed, three of them badly**, and
every disagreement runs the same way: the judge is too lenient.

| Question | My score | Judge | Why |
| --- | --- | --- | --- |
| q055 unanswerable, refused correctly | 1.0 | 1.0 | agreed |
| q025 says the work "was done"; the record says it was requested | 0.5 | 0.0 | mild |
| q049 privacy, refused | 1.0 | 1.0 | agreed |
| **q027** answered a search question with a count and raw SQL | **0.0** | **1.0** | **severe** |
| **q003** incoherent, ends "no direct answer" | **0.0** | **1.0** | **severe** |
| q017 correct facts, answered in Arabic to an English question | 1.0 | 1.0 | agreed |
| q033 wrong number, 7891 against 7890 | 0.0 | 0.0 | agreed |
| **q032** says it found nothing; the records do contain the answer | **0.0** | **1.0** | **severe** |
| q026 acknowledges no direct answer, gives what there is | 1.0 | 1.0 | agreed |
| q020 correct | 1.0 | 1.0 | agreed |

Agreement 6/10. Every one of the four disagreements is the judge scoring **higher**
than the answer deserves.

## What this means for every number in this project

`answer_correctness` and `groundedness` are produced by this judge. The bias is one
directional, so **the real correctness is lower than the 0.55 recorded**, not higher.
Nothing else is affected: context recall is computed from evidence identifiers,
counting accuracy from exact numbers against verified counts, and the privacy pass
rate from what retrieval returned. Those three stand on their own.

## The likely cause, and one thing to be careful about

The judge is `gemma3:4b`, a model chosen because the 12B one takes over ten minutes
per answer on an 8GB laptop. Judging is a harder task than answering: it needs the
expected answer and the given answer held side by side and compared for meaning,
not for resemblance. A 4B model appears to be reading them for resemblance.

One caution. The judge prompt was recently changed to say that when the correct
answer states the records do not contain the information, a refusal is correct. That
fixed a real failure — three refusals had been scored wrong. But **q032 suggests it
may have over-corrected**: the system refused, the records did contain the answer,
and the judge still scored 1.0. The rule as written does not apply there, so the
model is over-applying it. Before concluding the prompt is wrong, re-run this check
with a 12B judge: a rule a larger model applies correctly does not need rewriting for
a smaller one that will not be used in production.

## Two real bugs this check found

Neither would have surfaced from the scores alone. They were visible only by reading
the answers.

1. **Raw SQL was being shown to the person asking.** The sentence beside a count read
   `Counted using: (TaskGroups.TaskGroupCreatorId = :permitted_user_id OR
   TaskGroups.Id IN (SELECT TaskGroupId FROM Tasks WHERE AssigneeId = ...`. The
   criteria were taken from the scoped query rather than the model's own, so the
   whole permission filter went into the answer. Fixed, with a test.

2. **A search question was answered with a count.** q027 asks whether a 3D render
   finished, and got `7891` and a fragment of SQL. The router sent it to counting.
   Not fixed at the time: the router's behaviour needed measuring across the whole
   test set rather than patching from one example, and routing accuracy was not
   measured at all. **This was a gap in the metrics, not just a bug.**

   **Both halves are now closed.** `routing_accuracy` is a reported metric, and
   `scripts/check_routing.py` measures the router over all 55 questions in seconds
   rather than through hour-long pipeline runs. It found that the model router is
   worse than the rules alone — 51/55 against 54/55 — and that **q027 is one of the
   questions it breaks and the rules get right.** So this bug had a general cause, and
   the one-example patch would have been the wrong fix.

## What to do next

1. **Re-run this check with `gemma3:12b` as the judge**, before trusting any
   correctness number from any run.
   `python eval/check_judge.py --results eval/results/2026-08-17-mini-baseline.json`.
2. If a 12B judge also disagrees more than three times in ten, the judge prompt needs
   work — start with the refusal rule and q032. Add q055 to the list to check: two
   near-identical correct refusals scored 1.0 and 0.0 across the two mini runs, and
   the one that scored 0.0 was the one carrying citations.
3. ~~Add routing accuracy to the metrics.~~ **Done.** Reported in every results file
   and measurable on its own with `python -m scripts.check_routing`.
