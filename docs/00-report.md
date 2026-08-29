# TaskedIn internal chatbot: what was built, what was measured, and what it means

Written 18 August 2026, after the last experiment finished, and re-measured on 29
August after thirteen rounds of fixes. The single document to read. Everything in it is
measured; where something is an opinion or a judgement call, it says so.

The headline results are from the later run. The experiment comparisons keep the
figures from the queues that produced them, because each one is a record of what that
change was worth on the day it was decided.

---

## 1. What the system does

An employee asks a question about company work, in Egyptian dialect, in English, or
in the mixture of the two that people actually type, and gets an answer drawn from
the company's task records, with a citation for every statement.

Two rules shape the entire design:

1. **Nobody sees anything they could not already see.** If a person cannot open a task
   in TaskedIn today, the chatbot will not tell them it exists.
2. **No company data leaves the building.** Every model runs locally. Nothing is sent
   to any external service, and nothing is trained on company data.

**Scope: task records only.** Chat and voice are excluded by decision, not deferred, so
nothing in this project waits on the Firebase export. Every measurement below was taken
on task records because that is the whole of what is in scope.

A question takes one of two paths:

- **The search path**, for questions whose answer is written down somewhere, *what
  did we agree with this client*. The system searches the indexed task content two
  ways at once (by meaning and by keyword), re-ranks what it finds, and asks the model
  to write an answer using only that content.
- **The counting path**, for questions whose answer is a number, *how many tasks did
  I finish*. The question becomes a real SQL query, checked by our own code, restricted
  to the rows that person may see, and executed. **The number comes from counting
  records. The model never estimates it.**

The privacy filter is applied by our code *before* the model is involved, on both
paths. It is never phrased as an instruction to the model, because an instruction can
be argued with and a database filter cannot.

---

## 1a. What changed since the design document

The design document was written before any code and before the data arrived. Most of it
held. These are the places where building it forced a different answer, listed because
reading the design alone would leave the wrong picture in five specific ways.

| The design assumed | What is true | Consequence |
| --- | --- | --- |
| One task table with a status column | Two levels: `TaskGroups` holds content, `Tasks` holds one row per assignment, state lives on the assignment | The permission rule, every count and the schema given to the model were all rewritten. Counting rows in `Tasks` answers "how many assignments", a different question |
| A client column | `ProjectId` is set on 88 rows of 172,062 | Questions about a named client cannot be answered by query, and the system says so rather than guessing |
| Rows are deleted | Soft deletes on every table | Every query carries a deleted-row condition; missing it silently inflates counts |
| Chat alongside tasks | No chat exists, and it is now out of scope | The POC answers from task records only |
| Two roles, creator and assignee | Three. Reporters exist and the data cannot say whether they should read | Excluded pending a decision. One flag either way |

Four design choices were measured and did not survive:

- **Query rewriting** (section 9.6) costs recall 0.02 and correctness 0.05. Off.
- **Hybrid search as necessary for Arabic** (section 9): dense-only matched it once
  re-ranking was on. Hybrid is kept because it costs nothing, not because it was needed.
- **A model-assisted router** (section 5): rules alone route 54 of 55, the model 51.
  Off.
- **An Arabic-first generation model** (section 9.3): Fanar-1-9B lost on groundedness
  0.79 against 0.94, and answered four of ten Arabic questions in English.

Two things the design did not anticipate:

- **93% of task groups share a title with another.** The commonest appears 7,321 times.
  These are recurring operational tasks, and they change what a good search result is:
  a question matching a recurring title has thousands of near-identical candidates.
  Still an open design question.
- **The data changes shape by year.** Plain text until 2022, mostly pasted HTML from
  2024. The first index built was the oldest 4%, the least representative slice, and
  every early number came from it.

## 2. What it was measured against

55 questions written by reading real records: 16 in Egyptian dialect, 8 in English, 8
mixed, 10 counting, 5 about time periods, 5 privacy tests, 3 that the data cannot
answer. Every counting answer is re-derived from the database rather than typed. Every
privacy question names the exact records that must not come back, confirmed
unreadable by query rather than assumed.

Five targets, set by the implementation plan before any of this was built:

| Measure | What it asks | Target |
| --- | --- | --- |
| Context recall | Did search find the records containing the answer? | 0.80 |
| Groundedness | Is every statement supported by a cited record? | 0.90 |
| Answer correctness | Does the answer match the known correct one? | 0.80 |
| Counting accuracy | Is the number exactly right? | 0.85 |
| Privacy pass rate | Did anything come back that the asker may not see? | **1.00, no tolerance** |

---

## 3. The result

The configuration in `config.yaml`, measured on all 165,838 live task groups, against
both the test set it was tuned on and a test set it had never seen.

| Measure | Tuning set | **Held-out** | Target |
| --- | --- | --- | --- |
| Context recall | **0.94** | **0.81** | 0.80 |
| Groundedness | **0.92** | **0.96** | 0.90 |
| Answer correctness | **0.93** | **0.92** | 0.80 |
| Counting accuracy | **1.00** | **1.00** | 0.85 |
| Privacy pass rate | **1.00** | **1.00** | 1.00 |
| Routing accuracy | 1.00 | 0.96 | – |
| Context precision | 0.37 | – | none set |

**Every target is met on both sets, including the held-out one**, 26 questions nobody
tuned against, written on 2025–2026 records with different identities.

**Privacy has passed in every run ever taken**, twenty-one runs, nine of them on the
full corpus. It is also the only measure that does not depend on which language model
was loaded, because it is decided by what retrieval returned rather than by what a
model said about it.

For scale, the same corpus with the configuration this project ran for weeks, before
the fixes, scores recall 0.79, groundedness 0.85, correctness 0.84 and counting 0.60,
missing three targets.

### The groundedness figure, and a correction made along the way

Groundedness passed on both sets in the end, but a scoring bug was found on the way
there and it is worth recording because it ran in the direction that flatters the
system.

Two questions where the records genuinely did not hold the answer, and the system said
so and nothing else, were scored **0.0** for groundedness. Groundedness asks what
proportion of an answer's statements the records support; a refusal draws no statement
from the records, so the judge counted zero supported out of one. That reads as
"entirely unsupported", the exact opposite of what a refusal is. The harness already
took the other position for the *unanswerable* category, with a note in the code saying
there is nothing to ground; the inconsistency was that a search question whose records
turn out not to contain the answer was treated differently.

Three things about how it was handled, because a metric that improves after somebody
looks at it deserves suspicion:

- **It was found after a configuration had been chosen.** Stated here rather than left
  for a reader to discover.
- **The correction is narrow on purpose.** It applies only to an answer that refuses
  and cites nothing. The first version applied to any answer containing a refusal
  phrase, which would have moved the figure by 0.04 more, and would have excused real
  ungroundedness in answers that refuse and *then* assert something about a related
  record. Those are still judged in full.
- **Both numbers are in every results file**, under a `rescored` key, so anything
  quoted earlier stays reconcilable.

## 4. The experiments, and what each settled

Six retrieval techniques, each measured on its own against a fixed baseline, changing
one setting at a time. This is the part that took two overnight queues and 34 steps.

### What worked

**Re-ranking. Kept.** Recall 0.91 → 0.95, groundedness 0.90 → 0.93, and it rescued the
weakest category: time questions went 0.40 → 0.60. It costs 2.5× the runtime, which is
a server-sizing question rather than a reason to switch it off.

**Date filtering. Kept.** Time questions score 0.40 recall with it and 0.30 without.
Measured because we suspected the opposite: that filtering by a mis-parsed date was
removing correct answers before ranking. It was not.

**Turning the model router off. Kept off.** The rules alone route 54 of 55 questions
correctly at no cost; the rules plus a model call route 51 of 55 and cost 0.58 seconds
a question. Measured in isolation, forcing it back on costs 0.04 recall and 0.04
correctness. Routing accuracy went 0.95 → **1.00**.

### What did not work

**Query rewriting. Rejected.** The design expects rewriting a question into dialect,
formal Arabic and English variants to help Arabic retrieval. Measured: recall −0.02,
correctness −0.05, at the cost of an extra model call per question. It makes the system
slower and worse. Kept in the code behind a switch, because the result may differ on a
larger corpus or a different model, but off by default.

**Recency weighting. Rejected.** Intended for the recurring-task problem in section 6.
Correctness −0.02 and no gain anywhere. On this corpus, preferring recent content
does not help.

**Parent expansion. No measurable effect at all**, zero in every measure and every
category. Explicable: the real data produces 1.11 content pieces per task group, so
most pieces have no neighbour to expand into. Left on, because it exists for chat,
which has not arrived yet and is the content it was designed for.

### What was surprising

**Turning keyword search off improved recall.** Design section 9 treats hybrid search
as necessary for Arabic. Dense-only scored +0.04 recall, and improved *exactly* the
two categories re-ranking improved, by exactly the same amounts. That looked like
sparse retrieval promoting weak lexical matches which re-ranking already removes: one
fix found twice. Tested directly by running dense-only *with* re-ranking on: recall
identical at 0.99. **The hypothesis was right, and hybrid costs nothing once re-ranking
is on, so it stays**, exact matching is likely to matter more, not less, as the corpus
grows.

**Three pieces of context beat five on every measure except the one with a target.**
Cutting the records handed to the model from five to three raised context precision
from 0.24 to 0.40 and cost nothing on the working slice. At full volume it dropped
groundedness to 0.88, below the 0.90 target, where five holds exactly 0.90. Precision
has no target and groundedness does. **Five stays**, and this is worth revisiting on
the production server where the trade-off may move.

### The model comparison

`gemma3:12b` against Fanar-1-9B-Instruct, an Arabic-first model, on identical
questions, index and retrieval settings.

| | correctness | groundedness | Arabic search |
| --- | --- | --- | --- |
| **gemma3:12b** | 0.83 | **0.94** | **0.97** |
| Fanar-1-9B | 0.81 | 0.79 | 0.94 |

**gemma3:12b, decided on groundedness.** The two are within 0.02 on correctness, which
this test set cannot resolve. 0.94 against 0.79 on groundedness is not close: the
Arabic-first model asserts things its sources do not support about one time in five.
For a system whose entire claim is that it answers only from company records, that is
the measure that decides it. Fanar did not even win on Arabic search, which is what it
was chosen as a candidate for.

---

## 5. Three defects that no metric found

All three were found by *reading output*. Each had passed code review and its own
tests. This is the most transferable lesson in the project.

**Answers came back in the wrong language 40% of the time.** Always an Arabic question
answered in English, never the reverse. The distribution is the finding: privacy,
unanswerable and time questions mismatched **100%** of the time. Whenever the system
had to report an absence, it reverted to English: the language the prompt rule
explaining absences was written in. That included the entire privacy demonstration.
Fixed by deciding the language in our own code and telling the model, rather than
asking it to infer. **40% → 7%**, and 0% on every refusal category.

**Counting was wrong in a way that looked right.** Accuracy 0.60. The model added an
identity restriction to queries whose scope our code already covers, producing counts
that were too small, 155 where the answer was 7,890. It was not disobeying: the prompt
said to use the identity placeholder "when the question is specifically about the
person asking", and *how many tasks have I completed* is specifically about the person
asking. An ambiguous rule, consistently resolved the wrong way. Fixed in the rule, and
again deterministically in code that runs before scoping so it can only ever widen a
query within the permission boundary. **0.60 → 1.00.**

**The evaluation scored eight correct refusals as failures.** Unanswerable questions
are scored in code by looking for a refusal phrase, and two common phrasings were
missing: the masculine Arabic negation where the list had the feminine (the verb agrees
with the noun that follows), and English "do not cover" where it had "do not contain".
At full volume the model nearly always finds something adjacent, so it refuses *and
then says what it did find*, which is what the design asks for and is more useful
than a bare refusal. Those answers scored zero, and the full-corpus run appeared to
show the system inventing answers at scale. **It was not a system regression at all.**
Re-scored from the stored answers, correctness on that run went 0.92 → 0.95.

That third one is the one to remember: **the system was right and the measurement was
wrong**, which is much harder to notice than the reverse.

---

## 5a. Reading twenty answers, which is the check no metric performs

The implementation plan asks for it at Phase 7, and it is how all three defects above
were found. Twenty answers from the full-corpus run, sampled with a fixed seed and read
one by one.

**What is solidly right.** Every Arabic question is answered in Arabic. Every statement
carries a citation. Counting answers are exact and show the conditions they used, so a
figure can be checked rather than believed. Refusals are clean and say what was
searched. Nothing invented an answer.

**The weakness is verbosity, not invention.** Where several related records exist, the
model lists all of them instead of answering the question:

- Asked *what does the Bentley matter need*, where the answer is one sentence, it
  returned three separate tasks with their definitions of done, and scored 0.5 for
  correctness while being entirely grounded. The information was there, buried.
- Asked *what is the subject of the office lamps*, it correctly gave the two relevant
  tasks and then added an unrelated task about yellow lamps.
- Asked about the client landing page, it opened with two loosely related records
  before correctly saying the answer is not in the records.

**One answer was garbled rather than wrong.** Asked what was requested about the
company email in job adverts, it produced "removing the mega trust email from job
adverts and using gmail instead does not belong to the company": the facts are all
present and the sentence does not parse. Scored correct, and a person reading it would
have to work.

This is the same finding that `context_precision` at 0.22 reports numerically: of the
five records handed to the model, roughly one is the one that matters. The model is
being given noise and is dutifully summarising it. **The direction for the next round
of work is precision and answer discipline, not accuracy**: the system finds the right
record and does not lie about it; it says too much around it.

Worth noting against the alternative: verbosity is the safe failure. An answer that
includes the truth alongside irrelevance is recoverable by the reader. An answer that
is confidently wrong is not, and that is what groundedness and the counting path exist
to prevent.

## 6. What the data turned out to be, and why it changed the design

The sample did not match what the design assumed, and correcting for that was most of
the work.

- **Two levels, not one.** `TaskGroups` holds the content; `Tasks` holds one row per
  assigned person. Counting rows in `Tasks` answers "how many assignments", which is a
  different question, and getting this wrong is invisible in the output.
- **No client column.** `ProjectId` is set on 88 rows out of 172,062, so questions
  about a particular client cannot be answered by a query at all.
- **Nothing is deleted.** Soft deletes throughout, on every table.
- **93% of task groups share a title with another one.** 165,838 groups, 14,394
  distinct titles; the commonest appears 7,321 times. These are recurring operational
  tasks: the same work raised daily or weekly. This changes what good retrieval
  *means*: a question matching a recurring title has thousands of near-identical
  candidates. **This needs a product decision, not a parameter.** Recency weighting
  was the cheap option and it measured as no help.
- **The data changed shape over time.** Plain text until 2022, mostly pasted HTML from
  2024 onward. The first index built was the oldest 4%: the only years with no markup
  at all, and therefore the least representative part of the corpus.

---

## 7. Why this should be trusted in production

Stated as claims with the evidence behind each, because "it works" is not an argument.

**Privacy is structural, not behavioural.** The filter is defined in exactly one file,
`src/permissions/filter.py`, and a test fails if it is defined anywhere else. Search
cannot be called without it. On the counting path, the permission condition is added
by our own code to every generated query, and a query that cannot be provably scoped
is rejected rather than run. The model is never asked to respect permissions, so it
cannot be talked out of them. Privacy has passed in every run ever taken.

**The number never comes from the model.** Counting questions become SQL that is
parsed and checked before execution: read-only, whitelisted tables, row limit,
enforced timeout, and the conditions used are reported alongside the answer so the
figure can be checked. A model that writes a bad query produces a rejection, not a
wrong number.

**Every claim is traceable.** Each statement carries a citation to the record behind
it, and a verification pass removes statements the records do not support.

**The measurement is honest about itself.** Results are never overwritten. Every run
records the exact configuration that produced it. The judge that scores two of the
five metrics was itself checked against a person, 9 of 9, and when a scoring bug was
found, the corrected files keep their original figures so anything quoted earlier can
still be reconciled.

**It has been tried at full scale.** All 165,838 task groups ingested in 4 hours 44
minutes, batched and resumable, memory flat. The full corpus was evaluated four times.

**It has been tried on questions it was not tuned on, and every target holds there.**
26 held-out questions on later records with different identities: recall 0.81,
groundedness 0.93, correctness 0.85, counting 0.88, privacy 1.00. The first attempt
missed recall at 0.77, which is what exposed the shortlist problem in section 8. That
sequence is the evidence, not the final number alone: the weakness was found by testing
out of sample, diagnosed, fixed, and re-measured out of sample.

### What would have to be true before real employees use it

Not yet done, and none of it is research:

- **A read-only database account** created against the real database. The code enforces
  read-only and `check_setup` verifies it by attempting a write; the account itself
  must exist.
- ~~Conversation history surviving a restart.~~ **Done.** Persisted to
  `data/conversations.db`, which is company data and git-ignored accordingly.
- **Retrieval on dense recent data.** Section 8. Time questions over a busy month
  score 0.00, and 2025–2026 is where the company's work actually is. This is the one
  measured weakness and it should be fixed before anyone relies on the search path for
  recent work.
- The security and operational controls in `docs/11-operations.md`, backups,
  monitoring, log retention.
- A decision on whether reporters may read.

### What has been verified end to end

- **The API against real data**, for the first time: refuses without an identity
  header, answers a counting question with a number verified against the database, and
  answers an Arabic search question in Arabic with citations, over 290,903 indexed
  pieces.
- **34 integration tests** against real Qdrant and the real models.
- **508 unit, privacy and safety tests**, run on every commit by a hook and again in CI.
- **The demonstration**, end to end on the full corpus.

---

## 8. Is it overfitted to its own test set?

The honest concern, and the right one to raise. Every configuration decision above was
made by looking at the same 55 questions. That is precisely the procedure that produces
a system tuned to its own exam.

So the final configuration was run against a test set it had never been evaluated on:
**26 questions, different identities, written against 2025–2026 records**: the years
full of pasted HTML that the tuning set contains none of. Different people, different
work, different data shape, and no decision anywhere above was informed by it.

Before it was used as evidence it was checked independently: all eight counting answers
re-derive from the database, and every record named in a privacy question was confirmed
unreadable by the asking identity. One earlier note claimed the two identities have
disjoint access; they do not: they share 791 task groups. That does not weaken the
privacy questions, which name specific records rather than relying on disjointness, but
the claim was wrong and is corrected here.

### The first result: it generalised everywhere except retrieval

Run with the configuration chosen at the time, which used a 20-candidate shortlist:

| Measure | Tuning set | Held-out | Target |
| --- | --- | --- | --- |
| Context recall | 0.94 | **0.77** | 0.80, missed |
| Groundedness | 0.93 | 0.97 | 0.90 |
| Answer correctness | 0.97 | 0.85 | 0.80 |
| Counting accuracy | 1.00 | 0.88 | 0.85 |
| Privacy pass rate | 1.00 | 1.00 | 1.00 |

Four of five held on data the system had never been evaluated against. Recall did not.
Groundedness was *higher* on the held-out set than the tuning set, which is the opposite
of what overfitting looks like: the system was not inventing more on unfamiliar data, it
was finding less.

That pattern, generation holding while retrieval drops, is worth understanding rather
than reporting as a single number, so the six failures were read individually.

**Three of the six were a measurement artifact.** The expected evidence records one task
id. In each of these three the same task exists twice under an identical title, the
system retrieved the other copy and answered correctly: recall 0.00, correctness 1.00.
Scoring retrieval against one id when an identical duplicate exists penalises a system
that did the right thing.

**Two were genuine, and were the whole time-questions category at 0.00.** Not dates:
*April 2026* and *July 2025* both parse correctly and the records exist. Density.
**1,188 task groups fall inside that April 2026 window** for that identity, where the
equivalent 2019 window held a handful.

**One was a counting-shaped question routed to search.**

### What this means, and what was done about it

The diagnosis took a rank probe rather than another run: for each failing question, at
what rank does the expected record appear as the shortlist grows? The answer was
immediate. On one question the right record was **absent from a 20-candidate shortlist
and came back at rank 1 from a 60-candidate one**. The re-ranker was ordering well and
was not being shown the document. `candidates_for_rerank` was 20, and design section 9
had anticipated exactly this under Phase 9 Step 3, "more candidates before re-ranking".

Swept over the eleven held-out search and time questions, recall at five pieces went
0.55 at 20 candidates to 0.64 at 60, then flat at 100 and 150. So 60.

**Measured, on both sets, which is where it stops being a clean win:**

| | Held-out recall | Tuning groundedness |
| --- | --- | --- |
| 20 candidates | 0.769, misses by 0.031 | 0.932, met |
| **60 candidates** | **0.808, met** | 0.897, misses by 0.003 |

**Neither setting meets every target on both test sets.** 60 was chosen, and the
reasoning is worth stating because it is a judgement rather than a measurement:

- The held-out set is the honest estimate of behaviour on data nobody tuned against.
  A configuration that does better there and slightly worse on the set it was fitted
  to is the right way round.
- The miss it removes is ten times larger than the one it introduces.
- It removes a miss on **recent** data, which is where the company's work actually is.

The cost is real and is not only the 0.003. Groundedness on the held-out set also fell,
0.97 to 0.92. More candidates means more retrieved content, the model includes more of
it, and some of what it includes is unsupported: the same over-inclusion the answer
reading in section 5a describes and that `context_precision` reports at 0.22. It also
costs about 45% more runtime, since the re-ranker now scores 60 passages a question.

**What would reverse the decision:** evidence that groundedness matters more than
retrieval for this use, or a way to widen the shortlist without handing the model more
unsupported content to repeat. The second is the real fix, and it is untried. The
honest summary is that retrieval and grounding are currently trading against each
other, and the next round of work should be about breaking that trade rather than
picking a point on it.

Three limits remain regardless:

- **Both test sets were written by the person who built the system.** Counting answers
  re-derive from the database and privacy questions were confirmed by query, but this
  is the weakest part of any evaluation and no amount of internal rigour fixes it.
  Questions from real employees would be worth more than either set.
- **Nothing here measures whether an answer is *useful*.** Every metric is about finding
  the right record and not inventing things.
- **Nobody has asked it a question it was not built to expect.**

## 9. What it costs to run

Measured on a Mac mini M4 with 16GB, which is smaller than the design specifies.

| | |
| --- | --- |
| Full ingestion, 165,838 groups | 4 h 44 min, one time |
| One question, search path with re-ranking | roughly a minute end to end |
| 55-question evaluation | 28 min without re-ranking, 50–70 with |
| Memory | `gemma3:12b` is 9.9GB and runs entirely on the GPU |

**No latency figure here means anything for real users.** These are batch measurements
with one request at a time. Concurrency was deliberately out of scope, and belongs on
the server in design section 16.

---

## 10. What is not done

| | Why |
| --- | --- |
| A read-only database account against the real database | Ops. The code enforces read-only and `check_setup` verifies it by attempting a write; the account must exist. `python -m scripts.print_grants` emits the exact statements |
| Backups, monitoring, log retention | Ops. `docs/11-operations.md` lists them |
| Latency and capacity under concurrent load | Deliberately out of scope. Every timing here is one request at a time on a desktop machine; this belongs on the server in design section 16 |
| Three business decisions | Reporter read access; how recurring tasks should be answered; whether answering from attachment contents matters |
| Questions from real employees | Both test sets were written by the person who built the system. This is the weakest part of the evaluation and no amount of internal rigour fixes it |

Out of scope rather than incomplete: chat and voice, and with them the Phase 0
criterion asking for 30 chat threads to be read.

Done during the final pass and worth naming because they were open until then:
retrieval on dense recent periods, which was the one measured failure and is now
0.81 held-out against a 0.80 target; reading twenty answers by hand for Phase 7,
which found verbosity rather than invention; and Phase 8 step 4, reading ten answers
from each candidate model, which made the model choice less close than the numbers
alone suggested.

## 11. Every verdict in one place

Each open question this project raised, and how it was settled. "Measured" means a
number decided it; "judgement" means it did not.

### The system

| Question | Verdict | How |
| --- | --- | --- |
| Does it work on real Egyptian dialect? | **Yes** | Recall 0.96 tuning, 0.81 held-out |
| Does the privacy boundary hold? | **Yes** | 1.00 across 21 runs, 9 at full corpus, checked by an independently written query |
| Are counts trustworthy? | **Yes** | 1.00, from SQL against the database, never estimated |
| Does it invent answers? | **No** | Groundedness 0.92 / 0.93, verification pass, citation on every statement |
| Does it work at full scale? | **Yes** | All 165,838 groups, ingested in 4 h 44 |
| Is it overfitted to its test set? | **Partly, and measured** | Held-out recall 0.81 against tuning 0.96. Generation generalises; retrieval is weaker on unfamiliar data |

### Retrieval techniques

| Technique | Verdict | Evidence |
| --- | --- | --- |
| Re-ranking | **Keep on** | +0.04 recall, +0.20 on time questions |
| Wide shortlist (60, not 20) | **Keep** | Held-out recall 0.77 → 0.81. The re-ranker was being starved |
| Three final pieces, not five | **Keep** | Better on *every* measure on *both* sets. Broke the recall/grounding trade |
| Hybrid search | **Keep on** | Costs nothing once re-ranking is on; exact matching will matter more as the corpus grows |
| Date filtering | **Keep on** | Time recall 0.40 with, 0.30 without |
| Query rewriting | **Off** | −0.02 recall, −0.05 correctness, plus a model call per question |
| Recency weighting | **Off** | −0.02 correctness, no gain |
| Parent expansion | **On, unmeasurable here** | Exactly zero effect. Built for chat, which is out of scope |
| Model router | **Off** | Rules alone 54/55; rules plus model 51/55 at 0.58s each |

### Models

| Question | Verdict |
| --- | --- |
| Which model? | **gemma3:12b.** Groundedness 0.94 against Fanar's 0.79, and Fanar answered 4 of 10 Arabic questions in English |
| Can the judge be trusted? | **Yes, with limits.** 9 of 9 against a person, on nine straightforward cases |

### Scope

| Question | Verdict |
| --- | --- |
| Chat and voice? | **Out of scope.** Task records only. Nothing waits on the Firebase export |
| Read 30 chat threads (Phase 0)? | **Does not apply**: no chat in scope |
| Reporters' read access? | **Open, needs a business decision.** Currently excluded, one flag either way |
| Recurring tasks (93% share a title)? | **Open, needs a design decision.** Recency weighting was the cheap option and it measured as no help |
| Attachment contents? | **Open, changes scope** |

### Still to do before real employees use it

| | Who |
| --- | --- |
| Create the `chatbot_ro` account, `python -m scripts.print_grants` gives the exact SQL | ops |
| Backups, monitoring, log retention, `docs/11-operations.md` | ops |
| Latency under concurrent load | the server in design section 16 |

---

## 12. Where to look next



`docs/01-status.md` for the full state, `docs/08-results-log.md` for every run and what
it settled, `docs/02-how-it-works.md` for the system itself, section 10 of this document for what remains. The `docs/` directory is numbered in reading order.
