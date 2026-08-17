# Every setting, in plain English

Written for somebody who has not built one of these before. It explains what the
system does, what every setting in `config.yaml` means, why it has the value it has,
and what would be different if this were serving the whole company instead of proving
a point.

If you only read one section, read section 3 — it is the one that explains why a
results file can say `"query_rewriting": false` while `config.yaml` says `true`, which
is not a contradiction and not a mistake.

---

## 1. What the system actually is

Somebody asks a question in Egyptian Arabic, English, or both mixed together:

> ايه موضوع لمبات دبى؟

The system finds the company task records that answer it, and writes an answer
citing them. It never invents an answer, it never shows a person records they are not
allowed to see, and everything runs on our own hardware — no company data goes to
OpenAI or anyone else.

The technique is called **RAG**, retrieval-augmented generation. The name says the
order: **retrieve** the right records first, then let the language model **generate**
an answer *from those records only*. The model is not remembering anything about your
company. It is reading five records you just handed it and summarising them.

That distinction is the whole design. It is why the system can cite sources, why it
can be made to respect permissions, and why it says "the records do not cover this"
instead of making something up.

### The journey of one question

```
question
   │
   ├─ 1. ROUTE      is this a "find me" question or a "count them" question?
   │                 "how many tasks did I finish?"  → database (SQL)
   │                 "what happened with the insurance?" → records (search)
   │
   ├─ 2. SEARCH     find candidate records, filtered to what this person may see
   │                 - dense search  (by meaning)
   │                 - sparse search (by exact words)
   │                 - fuse the two lists
   │
   ├─ 3. RE-RANK    a second, slower, more accurate model re-orders the candidates
   │
   ├─ 4. GENERATE   the language model writes an answer from the top few records
   │
   └─ 5. VERIFY     a second pass checks every statement is supported by a record
```

### The words you need

**Piece.** We do not store whole task records; we store *pieces* of them. A piece is
one searchable chunk of text with its labels attached (who created it, when, which
task it came from). One task group usually becomes one piece; long ones become
several. Everything in the index is a piece. The system currently averages 1.12
pieces per task group.

**Embedding.** Turning text into numbers so a computer can compare meaning. Two
sentences that mean the same thing get similar numbers, even in different languages.

**Dense vector.** One list of 1,024 numbers representing *meaning*. Finds
"التأمين خلص؟" when the record says "insurance renewal completed", with no shared
words. Bad at exact rare strings — it has no idea what "task 2800" is.

**Sparse vector.** A weighted list of the *actual words* present, like a smarter
keyword search. Finds `لمبات دبى`, `odoo`, a person's name, a task number exactly.
Bad at paraphrase.

**Hybrid.** Doing both and merging the results. Your questions need both: they are
conversational (needs dense) and full of specific Arabic task names (needs sparse).

**Re-ranker.** A slower, more accurate model that takes ~20 candidates and re-orders
them properly. Search is fast and rough; the re-ranker is slow and precise, so it is
only run on the shortlist.

---

## 2. The three places settings live

This trips people up, so it is worth being explicit.

| Where | What it means | Example |
| --- | --- | --- |
| `config.yaml` | **What the server will run.** The design. Never edited to make a local experiment work | `use_reranking: true` |
| `--set` on a run | **A deliberate override for one experiment.** Recorded in the results file | `--set retrieval.use_reranking=false` |
| Environment variables | Local plumbing: which database, which collection | `QDRANT_COLLECTION=taskedin_full` |

Every results file records **both**: `config_snapshot` is `config.yaml` as written, and
`_overrides` is what was changed for that particular run. So a number can never be
attributed to the wrong configuration.

---

## 3. Why the baseline says `query_rewriting: false`

This is your question, and it is the most important idea in the whole measurement
setup.

`config.yaml` says `use_query_rewriting: true`. The baseline results file says
`"query_rewriting": false`. Both are correct.

**Ground rule: change one thing at a time.** If you turn on re-ranking and query
rewriting together and the score improves, you do not know which one helped — and you
cannot undo the one that hurt. So the measurement works like this:

1. Run a **baseline** with the techniques being tested switched **off**.
2. Run again with **exactly one** switched on.
3. The difference is what that one technique is worth.

That is why the baseline has both `reranking: false` and `query_rewriting: false`.
It is the floor to measure from, not a recommendation.

Tonight's queue does exactly that:

| Run | What changed vs baseline | Question it answers |
| --- | --- | --- |
| `mini-baseline` | nothing — both off | the number everything else is measured against |
| `reranking-on` | re-ranking **on** | is the slow precise re-ranker worth its cost? |
| `rewriting-on` | query rewriting **on** | does rewriting the question help Arabic? |
| `hybrid-off` | sparse search **off** | what is exact-word search actually contributing? |
| `parent-expansion-off` | surrounding context **off** | do neighbouring pieces help? |
| `recency-weight` | prefer recent records | does this fix the recurring-task problem? |

`config.yaml` is left alone through all of it, so it keeps describing what the server
should run. A previous session once committed a temporary model swap into
`config.yaml` by accident, and the record of what the server runs was wrong until
somebody noticed.

---

## 4. Every setting, one by one

### `models`

| Setting | Value | What it is | Why |
| --- | --- | --- | --- |
| `embedding` | `BAAI/bge-m3` | Turns text into dense + sparse vectors | The only mature model producing **both** in one pass, and strong on Arabic. See section 6 |
| `reranker` | `BAAI/bge-reranker-v2-m3` | Re-orders the shortlist | Same family, same multilingual training, reads question and record *together* so it is far more accurate than the search step |
| `generation` | `gemma3:12b` | Writes the answer | Good Arabic, runs locally, fits in memory. Measured at 4.2s per answer on this Mac |
| `sql_generation` | `gemma3:12b` | Writes the SQL for counting questions | Separate setting because the best model at Arabic is not always the best at SQL |
| `judge` | `gemma3:12b` | Grades answers during evaluation | Deliberately separate: a 4B judge was too generous and passed answers it should not have |

### `chunking` — how records are cut into pieces

| Setting | Value | What it means |
| --- | --- | --- |
| `task_max_tokens` | 600 | A task description longer than ~600 tokens gets split |
| `chat_max_tokens` | 400 | Same, for chat messages |
| `chat_messages_per_piece` | 8 | Group 8 chat messages into one piece |
| `chat_overlap_pct` | 10 | **Consecutive pieces share 10% of their text** |
| `chat_time_gap_break_hours` | 6 | A 6-hour silence starts a new conversation |
| `transcript_seconds_per_piece` | 45 | For audio transcripts, if they ever arrive |

**Why overlap exists.** If you cut text at a hard boundary, a sentence that straddles
the cut is destroyed — half in one piece, half in the next, and neither piece makes
sense on its own. Overlap means the end of piece 1 is repeated at the start of piece
2, so a sentence spanning the boundary survives intact in at least one of them. 10%
is the standard trade-off: enough to protect boundaries, little enough that you are
not storing everything twice.

**Important, and slightly surprising: for your data none of this fires.** Of the 3,000
longest task descriptions, **zero** exceed the 600-token threshold once HTML markup is
stripped — the longest is 292 tokens. Task descriptions are long because of markup,
not because of content. So task chunking never triggers, and `chunk_overlap_pct: 10`
in the results file is currently describing something that does not happen. It will
matter when the Firebase chat export arrives, because conversations *are* long.

That is a genuine finding, not an oversight: it is why "tune the chunk size" is
explicitly **not** on tonight's list. There is nothing to tune yet.

### `retrieval` — finding the right records

| Setting | Value | What it means | Why this value |
| --- | --- | --- | --- |
| `dense_limit` | 40 | Take 40 results from meaning-search | Wide enough to catch the answer, small enough to stay fast |
| `sparse_limit` | 40 | Take 40 from exact-word search | Same |
| `fusion` | `rrf` | How the two lists are merged | **Reciprocal Rank Fusion** — merges by *position* not score, so two incomparable scoring scales can be combined honestly |
| `candidates_for_rerank` | 20 | Shortlist handed to the re-ranker | The re-ranker is slow; 20 is the affordable shortlist |
| `final_pieces` | 5 | How many records the model finally reads | More context is not better — it dilutes attention and invites the model to wander |
| `parent_pieces_each_side` | 1 | Also include the piece before and after | Context: a message alone can be meaningless without the one before it |
| `search_ef` | 256 | How hard the index searches before settling | **Raised from the default because of a real bug.** See below |
| `use_hybrid` | true | Use both searches | Your data needs both |
| `use_reranking` | true | Use the re-ranker | **Measured: keep it.** Recall 0.91 → 0.95, time questions 0.40 → 0.60, at 2.5× the runtime |
| `use_query_rewriting` | true | Rephrase the question before searching | On in the design; being measured now |
| `use_parent_expansion` | true | Include neighbours | Being measured now |
| `use_date_filter` | true | "in May 2019" restricts by date | **Measured: it helps** — 0.40 recall with, 0.30 without |
| `recency_weight` | 0.0 | Prefer recent records | Off by default; being measured now |

One switch that is missing from this table and should not be: **`use_model_router`
has no entry in `config.yaml`.** It is a `True` default in `src/pipeline.py`, so it
cannot be overridden with `--set` and every run so far has used it. It has now been
measured on its own — the rules alone route 54 of 55 questions correctly, the rules
plus the model 51 of 55 at 0.58 seconds a question — so it should be turned off and
given a switch like everything else here. Held until the current experiment queue
finishes, for the one-change-at-a-time reason in the section above.

**`search_ef: 256` deserves its own paragraph**, because it fixed something nasty.
The vector index does an approximate search — it explores part of the graph and stops.
With the default setting and a permission filter applied, *the same question returned
different records on different runs*: a matching record appeared in three runs out of
five. Every A/B comparison would have been meaningless, because the baseline moved on
its own. Raising `search_ef` makes it explore more before settling, and the fusion was
rewritten with a defined tie-break. Retrieval is now repeatable.

**Query rewriting** means: before searching, ask the model to rephrase the question —
into formal Arabic, into English — and search with all versions. The theory is that
people ask casually while records are written formally. On the laptop it produced
nonsense like *"لمبات دبى in the sense of modern standard Arabic"* and cost a correct
answer. Tonight re-tests it with a 12B model, which may do it properly.

### `generation` — writing the answer

| Setting | Value | What it means |
| --- | --- | --- |
| `temperature` | 0.1 | Randomness. 0 = same answer every time, 1 = creative. Near-zero because we want facts, not variety |
| `max_tokens` | 800 | Longest answer allowed |
| `require_citations` | true | Every claim must point at a record: `[task_db:2800]` |
| `verification_pass` | true | A second pass re-reads the answer against the records and removes unsupported claims |
| `seed` | 42 | Fixes the randomness so a re-run gives the same answer |

**Why `seed` matters for measurement.** Low temperature narrows variation but does not
remove it. Without a fixed seed, running the same test twice gives slightly different
scores, and a real improvement of 2 points cannot be told apart from noise.

### `sql` — the counting path

| Setting | Value | Why |
| --- | --- | --- |
| `read_only_user` | `chatbot_ro` | The account **physically cannot** modify data. Our query checker is the second line of defence, not the first |
| `allowed_tables` | 4 tables | The model may not query anything else |
| `row_limit` | 1000 | A runaway query cannot drag the database down |
| `timeout_seconds` | 10 | Same |

Counting questions ("how many tasks did I finish?") do **not** go through search. You
cannot count reliably by reading five records. They go to the database as a real SQL
query, with the permission condition verified present on the executed statement.

### `permissions`

`include_reporters: false` — being listed as a *reporter* on a task does not grant
read access. Creators and assignees only.

This is a deliberate, reversible choice, and it is the single most important open
question for the CTO: **showing somebody less than they are entitled to is an
annoyance; showing them more is a data breach.** So the default is the safe one until
a human decides. `--include-reporters` flips it.

---

## 5. Reading a results file

From the current baseline, run at 04:11 this morning on 6,700 task groups:

| Measure | Result | Target | Met | What it means |
| --- | --- | --- | --- | --- |
| `privacy_pass_rate` | **1.00** | 1.00 | **yes** | Nobody saw a record they should not. **No tolerance** |
| `context_recall` | **0.91** | 0.80 | **yes** | Did we find the right records? |
| `groundedness` | **0.90** | 0.90 | **yes** | Is every statement backed by a record, i.e. no invention? |
| `answer_correctness` | **0.85** | 0.80 | **yes** | Does the answer match the known-correct answer? |
| `counting_accuracy` | 0.60 | 0.85 | **no** | Are the counting numbers right? |
| `routing_accuracy` | 0.95 | – | – | Did each question reach the right path? |
| `context_precision` | not measured | – | – | Needs evidence recorded piece-by-piece; the test set records it per task |

**This is a good result.** Four of five targets met, including the one with no
tolerance. For comparison, the laptop's last baseline was recall 0.75, groundedness
0.83, correctness 0.55.

**`counting_accuracy: 0.60` is the thing to look at**, and it is worth being honest
about: measured directly through the SQL path a few days ago it was 10/10. Through the
full pipeline it is 6/10. That is a real finding and it is exactly what a full run is
for. The four failures are not random:

| Question | Expected | Got | What it looks like |
| --- | --- | --- | --- |
| q037 | 622 | **237** | 237 is the correct answer to **q038**, and 622 is the correct answer to **q039**. The same question is deliberately asked by two different identities, and the generated SQL scoped it to the wrong one |
| q033 | 7,890 | 155 | Wrong filter — counted a much narrower set |
| q042 | 225 | 135 | Date-range boundary |
| q041 | 714 | *refused* | Routed to search instead of counting, then honestly said it could not answer |

Three of the four are **SQL generation**, not counting logic — the scope condition
and the date boundary. One is a routing miss. None of them is the arithmetic. That is
a much more actionable finding than "counting is 0.60", and it is the kind of thing
only a full run surfaces.

`context_precision: null` means *not measured*, not zero. Reporting 0.00 would look
like "we retrieved nothing but noise", which is a very different and much worse claim.

---

## 6. Why these models and not the newest ones

You will see leaderboards saying newer embedding models beat BGE-M3. They do, on
aggregate scores. It still does not make them right here:

- **BGE-M3 produces dense *and* sparse in one pass.** Qwen3-Embedding, Arctic-Embed,
  Jina v3 are dense-only. Swapping would delete half your retrieval and force a
  separate keyword system.
- **The obvious replacement for that half does not work in Arabic.** SPLADE, the
  leading learned-sparse model, is English-only and expects documents translated into
  English. BM25 works but needs Arabic stemming built by hand.
- **Retrieval is not the bottleneck.** It is at 0.91 against a 0.80 target. Counting
  is at 0.60. Optimising retrieval optimises the part that already works.
- **Aggregate benchmarks are not your task.** This project already learned this the
  hard way: Arabic-*specialised* embedding models scored *lower* on retrieval, because
  they are trained to compare sentence similarity, not to find documents that answer
  a question.

---

## 7. What would be different for real

This is a proof of concept: prove it works, honestly, on real data. A production
system for the whole company differs in ways that are mostly *not* about the AI.

| | Proof of concept (now) | Production |
| --- | --- | --- |
| **Hardware** | Mac mini M4, 16GB, shared between everything | Dedicated GPU server, 24–48GB VRAM |
| **Model size** | `gemma3:12b` quantised to ~4 bits | Same model at full precision, or larger |
| **Corpus** | 6,700 groups for experiments; 165,838 tonight | All of it, kept up to date |
| **Updating** | Rebuild the index by hand | Incremental: only new/changed records, on a schedule |
| **Who can ask** | A header saying who you are (`TASKEDIN_DEV_AUTH`) | Real TaskedIn login. **The current mode is a development shortcut and must never be enabled in production** |
| **Database access** | SQLite file, read-only by convention | A real `chatbot_ro` account that *cannot* write |
| **Conversation memory** | In memory, lost on restart | Stored properly |
| **Concurrency** | One question at a time | Many users at once; needs queuing |
| **Chat messages** | Not included — the Firebase export has not arrived | Included, and this is where chunking finally matters |
| **Attachments** | Splitter written, nothing calls it | Decision needed: do spreadsheet contents need answering from? |
| **Monitoring** | Log files you read yourself | Alerting, dashboards, audit retention |
| **The judge** | A local model grading answers | Only ever a development tool. Never grades production traffic |

**What would *not* change:** the retrieval design, the permission filter, the citation
requirement, the refusal behaviour, and the rule that no data leaves our machines.
Those are the parts being proven now.

### The honest limits, for the CTO conversation

1. **`answer_correctness` and `groundedness` depend on a model grading another
   model.** That judge failed its own check on the laptop — it agreed with a human 6
   times out of 10, and every disagreement was the judge being too generous. It has
   not yet been re-checked with the 12B model. Until it is, quote those two numbers
   with that caveat. Recall, counting and privacy do **not** depend on the judge.
2. **Everything measured so far is 2019–2021 data**, which contains no HTML. Two
   thirds of the corpus is from the markup years. Tonight's full-volume run is the
   first measurement across all of it.
3. **93% of task groups share a title with another.** Recurring operational work. It
   changes what "the right answer" even means for "what happened with X", and it needs
   a decision, not just a parameter.
4. **No chat data yet.** Conclusions cover task records only.

---

## 8. Where to look

| File | What it holds |
| --- | --- |
| `config.yaml` | Every setting above, as the server will run it |
| `logs/summary.txt` | One line per step of the overnight queue |
| `logs/comparisons.txt` | Each experiment against the baseline |
| `eval/results/*.json` | Every run ever, never overwritten |
| `docs/08-results-log.md` | The human record: what changed, what it did, what we concluded |
| `docs/01-status.md` | What is proven, what is not |
| `docs/02-how-it-works.md` | The system in more technical detail |
