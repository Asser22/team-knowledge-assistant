# Results summary

Run `5270519b`, 2026-08-17. 55 questions.

**Not all targets met.** The table below shows which.

## Every metric against its target

| Measure | Target | Result | Met | Baseline | Change |
| --- | --- | --- | --- | --- | --- |
| Context recall, finding the right content | 0.80 | 0.79 | **no** | 0.91 | -0.12 |
| Groundedness, statements supported by sources | 0.90 | 0.85 | **no** | 0.90 | -0.06 |
| Answer correctness | 0.80 | 0.84 | yes | 0.85 | -0.01 |
| Counting question accuracy | 0.85 | 0.60 | **no** | 0.60 | no change |
| Privacy tests passed | 1.00 | 1.00 | yes | 1.00 | no change |

The privacy target has no tolerance. It is a blocking measure, not a number to optimise.

## By question category

| Category | Recall | Grounded | Correct |
| --- | --- | --- | --- |
| Search questions in Egyptian dialect | 0.81 | 0.78 | 0.94 |
| Search questions in English | 0.56 | 0.81 | 1.00 |
| Search questions mixing both languages | 0.75 | 0.81 | 0.75 |
| Counting questions | — | — | 0.60 |
| Time period questions | 0.40 | 0.60 | 0.60 |
| Privacy tests | — | — | 1.00 |
| Questions the data cannot answer | 1.00 | — | 1.00 |

A dash means the measure does not apply to that category, not that it scored zero. Counting questions have no evidence records to find, and a privacy test passes by returning nothing at all.

## What was chosen, and why

- Language model: **gemma3:12b**
- Embedding model: BAAI/bge-m3
- Re-ranking model: BAAI/bge-reranker-v2-m3
- Sampling seed: 42, so this run can be reproduced

The language model was chosen by measuring candidates on our own test set under identical conditions, using `eval/compare_models.py`. Record the reason for the choice here: which model handled dialect best, and whether a smaller model came close enough to prefer it for the hardware saving (Phase 8 Step 6).

## What each Phase 5 technique contributed

| Technique | In the final system | Contribution |
| --- | --- | --- |
| Keyword search combined with meaning search | yes | see docs/08-results-log.md |
| Re-ranking | no | see docs/08-results-log.md |
| Question rewriting | no | see docs/08-results-log.md |
| Surrounding conversation | yes | see docs/08-results-log.md |
| Date filtering | yes | see docs/08-results-log.md |
| Groundedness verification pass | yes | see docs/08-results-log.md |

Each contribution is the change measured when that technique alone was turned off, recorded in `docs/08-results-log.md`. Copy the figures across once Phase 5 is complete.

## Limits, stated honestly

- Exact counting works on task records, which are structured. It does not work on
  chat text. A question like "how many times did someone mention the budget in chat"
  has no exact answer, and the system says so rather than producing a number that
  looks precise but is not.
- Voice recordings are not included. That is phase 2 of the design document.
- Invented answers are made rare and traceable, not impossible. Every statement can
  be checked against the record it cites, and a verification pass removes statements
  the records do not support, but no system of this type can guarantee it will never
  make a mistake.
- Hidden instructions inside company content are contained by the privacy filter
  rather than fully prevented. The worst case is that the model reveals content the
  person asking was already allowed to see.
- The figures in this summary come from our own test set on our own data. They are
  not comparable to published benchmark numbers.
- Speed and capacity for many users at once were not measured. They are deliberately
  out of scope for the proof of concept.

## What comes next

Voice processing, sizing for the full company, and the three remaining AI systems that reuse this foundation: the task description helper, the task assignment helper, and the skills evaluation system.

## Evidence behind this page

- `docs/08-results-log.md` — every run from baseline to final, with what changed
- `eval/results/` — the recorded result of each run, including this one
- `docs/10-phase-checklist.md` — every phase gate and its state
