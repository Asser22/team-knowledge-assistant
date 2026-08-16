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

Precision is not measured: it needs evidence recorded piece by piece, and the test
set records it per task. It is reported as "not measured" rather than 0.00, which
would be indistinguishable from retrieving nothing but noise.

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

Three of those five push the numbers down, and the fourth — a 4B model judging a 4B
model's answers — makes every number less trustworthy in both directions. The one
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

**Time questions, recall 0.30.** The worst category by a distance, and the most
likely to be a real defect rather than a small model. Date filtering narrows the
candidate set before ranking, so a date parsed slightly wrong removes the answer
entirely rather than ranking it lower. Worth measuring with `--set
retrieval.use_date_filter=false` before assuming anything.

**Unanswerable questions, correctness 0.00.** Every one of them refused, which is
the behaviour we want. The judge scored the refusals as wrong answers. Before
reading this as a failure, check whether the judge is grading "did it refuse" or
"did it match my expected wording" — `eval/check_judge.py` exists for exactly this,
and the design requires that check before trusting any judged number.

## What each Phase 5 technique contributed

Phase 5 adds one technique at a time and measures each separately. Record the
change in each metric here, so the final report can state what each one was worth.

Each technique has its own switch in `config.yaml` under `retrieval`. To measure
one, turn it off, run the evaluation, and compare against the run with everything
on. Every switch is recorded in the results file, so a run can always be
reproduced.

| Technique | Switch | Recall change | Correctness change | Kept? |
| --- | --- | --- | --- | --- |
| Keyword search combined with meaning search | `use_hybrid` | | | |
| Re-ranking | `use_reranking` | | | |
| Question rewriting | `use_query_rewriting` | | | |
| Surrounding conversation | `use_parent_expansion` | | | |
| Date filtering | `use_date_filter` | | | |
| Adjusted splitting | `chunking.*` | | | |

Date filtering should be judged on the time period category alone, and question
rewriting on the Arabic categories, since that is where each is expected to help.
The overall average will hide both.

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
