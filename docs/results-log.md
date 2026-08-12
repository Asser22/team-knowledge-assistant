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
| | | | | | | | | *No runs yet. The first row will be the Phase 3 baseline, once the test set exists.* |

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
