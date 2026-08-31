# Results summary

Run `7de574e0`, 2026-08-30. 55 tuning questions, and run `5b24a779` on the 26 held-out
questions the project made no decision from.

**All targets met.**

## Every metric against its target

| Measure | Target | Result | Met | Baseline | Change |
| --- | --- | --- | --- | --- | --- |
| Context recall, finding the right content | 0.80 | 0.96 | yes | 0.91 | +0.05 |
| Groundedness, statements supported by sources | 0.90 | 0.94 | yes | 0.90 | +0.04 |
| Answer correctness | 0.80 | 0.85 | yes | 0.85 | no change |
| Counting question accuracy | 0.85 | 1.00 | yes | 0.60 | +0.40 |
| Privacy tests passed | 1.00 | 1.00 | yes | 1.00 | no change |

The privacy target has no tolerance. It is a blocking measure, not a number to optimise.

## The held-out set

26 questions on later records with different identities, written after the
configuration was fixed and used for no decision in the project. It is the only
evidence here about questions nobody tuned against.

| Measure | Target | Result | Met | 18 August |
| --- | --- | --- | --- | --- |
| Context recall | 0.80 | 0.83 | yes | 0.81 |
| Groundedness | 0.90 | 0.95 | yes | 0.93 |
| Answer correctness | 0.80 | 0.81 | yes | 0.85 |
| Counting accuracy | 0.85 | 1.00 | yes | 0.88 |
| Privacy | 1.00 | 1.00 | yes | 1.00 |

Recall on this set sits one point above its target and is the measure with the least
room in it. Two questions carry the whole margin, both of the same kind: a business
measure named in a record, asked about by name, where the corpus holds the answer in
prose and nothing in the database corresponds to it.

## By question category

| Category | Recall | Grounded | Correct |
| --- | --- | --- | --- |
| Search questions in Egyptian dialect | 0.97 | 1.00 | 0.97 |
| Search questions in English | 0.81 | 0.88 | 0.88 |
| Search questions mixing both languages | 1.00 | 0.94 | 1.00 |
| Counting questions | - | 1.00 | 1.00 |
| Time period questions | 0.70 | 1.00 | 0.70 |
| Privacy tests | - | 1.00 | 1.00 |
| Questions the data cannot answer | - | 1.00 | 1.00 |

A dash means the measure does not apply to that category, not that it scored zero. Recall asks how much of the recorded evidence the search found, and no evidence is recorded for the three categories that do not search prose: a count is checked against the database, and a privacy test passes by returning nothing at all.

Time period questions are the weakest category and the honest place to look first.
Three of the seven across both sets are wrong, against none of the eighteen counting
questions and none of the ten privacy ones.

Across both sets, 66 of 81 answers are fully correct, 4 partly, and 11 not. The eleven
are not spread evenly: every question that produces a number is right, every question
about permission is right, every question the data cannot answer is turned down
correctly, and all eleven are in searching prose. Six of them say plainly that they did
not find an answer, which is a miss and reads as one. None invents anything.

## What was chosen, and why

- Language model: **gemma3:12b**
- Embedding model: BAAI/bge-m3
- Re-ranking model: BAAI/bge-reranker-v2-m3
- Sampling seed: 42, so this run can be reproduced

Chosen by running each candidate over the same questions, the same
index and the same retrieval settings:

| Model | Correctness | Groundedness |
| --- | --- | --- |
| gemma3:12b | 0.83 | 0.94 |
| hf.co/mradermacher/Fanar-1-9B-Instruct-GGUF:Q4_K_M | 0.81 | 0.79 |

Groundedness decided it rather than correctness: the candidates sit within the noise this test set can resolve on correctness, and do not on whether their statements are supported by the records they cite.

## What each Phase 5 technique contributed

| Technique | In the final system | Contribution |
| --- | --- | --- |
| Keyword search combined with meaning search | yes | turning it off: recall +0.04, grounded -0.01 |
| Re-ranking | yes | turning it on: recall +0.04, grounded +0.03, correct +0.01 |
| Question rewriting | no | turning it on: recall -0.02, grounded +0.01, correct -0.04 |
| Surrounding conversation | yes | turning it off: grounded -0.01 |
| Date filtering | yes | time questions 0.40 with, 0.30 without |
| Groundedness verification pass | yes | removes unsupported statements before the answer is returned |

Each figure is the change measured when that technique alone was altered, against a run identical in every other setting. Per category detail is in `docs/08-results-log.md`.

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

- `docs/08-results-log.md`: every run from baseline to final, with what changed
- `eval/results/`: the recorded result of each run, including this one
- `docs/10-phase-checklist.md`: every phase gate and its state
