# The judge check, Phase 3 Step 4

> **Status, 17 August 2026: this result is from a 4B judge on the laptop and has not
> been re-run.** Every run since has judged with `gemma3:12b`, which is the model the
> design specifies, so the failure below may already be fixed — or may not. Nobody
> knows, and that is the problem. **Re-running this is the single highest-value
> attended task left**, ahead of any further experiment:
>
> ```bash
> python eval/check_judge.py --results eval/results/2026-08-17-mini-baseline.json
> ```
>
> Two things sharpen it since this was written. Re-ranking moved `answer_correctness`
> by −0.01, and reading the two questions behind that shows both were judge errors,
> not system errors — on one, two near-identical correct refusals scored 1.0 and 0.0.
> **So the judge currently moves the headline number by more than the experiments
> do.** And `routing_accuracy` has since been added as a metric, which was the third
> recommendation at the bottom of this file.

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
