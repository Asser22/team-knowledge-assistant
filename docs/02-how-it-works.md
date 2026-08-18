# How it works

Read this to understand the system. It explains what happens, why it happens that
way, and which file to open. Roughly half an hour end to end.

The other documents answer different questions: `status.md` what is done and what to
do next, `setup.md` how to install it, `commands.md` what to type,
`troubleshooting.md` what to do when something is wrong.

---

## 1. The two rules

Everything below follows from two constraints. They are not features, they are the
shape of the design.

**Every employee sees only what they are already allowed to see.** A task is visible
to the person who created it and the people assigned to it. Nobody else. Chat
inherits the task's rule. If someone cannot open a task in TaskedIn today, the
chatbot must tell them nothing about it.

**Everything runs on our own servers.** No company data goes to any outside service.
No model is trained on company data.

The first rule is why the system does not train a model on the data, which would be
the obvious approach. A trained model knows what it learned for every user, and there
is no way to make it forget one fact for one person and remember it for another. So
instead the model is given the relevant records at the moment of asking, filtered to
that person first. The language ability comes from the model; the company knowledge
comes from the records handed to it. That is retrieval augmented generation.

It is also why the filter lives in our code rather than in the prompt. If private
content reaches the model, the model knows it, and we would be relying on it to
decide, correctly and every single time, not to reveal it: no matter how the
question is phrased, in two languages, including indirectly. Models make judgement
calls and sometimes get them wrong. So the content is removed before the model sees
it. When the chatbot says "I do not have access to that", it is describing a fact,
not making a decision we trusted it with.

---

## 2. The journey of a question

Everything goes through one function: `ask()` in [`src/pipeline.py`](../src/pipeline.py).
The API and the evaluation harness both call it, so what is measured is what runs.

```
question + user_id (from the session, never from the request body)
    │
    ├─ router ─────────────────────────────► which path?
    │
    ├── COUNTING PATH ─────────────► a real SQL query
    │
    ├── SEARCH PATH ───────────────► the index
    │
    └─ answer, with citations, in the language asked
```

### 2a. The router decides

[`src/router/router.py`](../src/router/router.py)

Some questions are answered by text, some by arithmetic, and they need completely
different handling. *"What did we agree with the client?"* is written down somewhere.
*"How many tasks did we close last quarter?"* is not, and this is the important part:
if you give a model five retrieved records and ask how many times something happened,
it will produce a number that sounds reasonable. If the true answer is 47 it may say
"around 50", presented confidently as fact. So counting questions go to the database
instead.

Unambiguous cases are decided in code, not by the model: "how many", "كام", "list my
open tasks". The model is asked only about the rest. When the model is unavailable the
fallback is search, because a misroute to search gives a less direct answer, whereas a
misroute to counting could give a wrong number.

Note that some questions *look* like search but are really database questions:
*"what is the status of this task"* and *"list my open tasks"* are both answered better
by a query.

### 2b. The search path

[`src/search/retrieve.py`](../src/search/retrieve.py), function `search()`

Five steps, in this order:

**1. Rewrite the question.** Someone types dialect, short and informal. The content
may be written formally, or in English. So the question becomes three: the original,
a formal Arabic version, and an English one, plus pronouns resolved from the
conversation. All three are searched.

**2. Apply the filter.** The permission filter, plus a date filter if the question
names a period. This happens *before* the search, not after.

**3. Search twice, at once.** Meaning-based search finds content phrased differently
from the question. Keyword search finds exact things: a task number, a client name,
an unusual name, which meaning search is bad at. Both weaknesses are real in this
data, so both run and the results are fused. One embedding model produces both
representations, which is a large part of why BGE-M3 was chosen.

**4. Re-rank.** The first search is fast and approximate. A cross-encoder then reads
the question and each candidate together, which is more accurate but slower. It only
runs on the shortlist rather than the whole index. The shortlist is 60 candidates and
the best 3 survive; both numbers were measured rather than assumed, and the reasoning is
in `config.yaml` beside them.

**5. Add the surrounding conversation.** A chat piece is matched precisely but may be
a fragment. The pieces immediately before and after it, from the same task, are added
so the model sees the whole exchange. **The filter is re-applied here**, expansion
must never widen access.

Then the model writes the answer from those pieces and nothing else.

### 2c. The counting path

[`src/sql/counting.py`](../src/sql/counting.py)

The model writes a SQL query, and then our code takes over. In order:

1. **Check the statement**, [`safety.py`](../src/sql/safety.py). SELECT only.
   Comments stripped first, because a comment can hide a second statement. Anything
   referencing a table outside the allow list is rejected, as is any statement with
   an unfilled placeholder left in it. That last one is not hypothetical: told not
   to write user filtering, the model wrote `TaskGroupCreatorId = [user_id]` and two
   real counting questions failed. A placeholder that happened to name a real column
   would have run and answered a different question than the one asked.
2. **Scope it to permitted rows**, [`scope.py`](../src/sql/scope.py). The `tasks`
   table becomes a subquery of only the rows this person may see. **If the query
   cannot be provably scoped, it is rejected**, not run. A query mentioning `tasks`
   twice is rejected for this reason: rewriting several references correctly across
   arbitrary SQL is error-prone, and being wrong here means disclosing data.
3. **Bound it**: a row limit and a timeout ([`timeout.py`](../src/sql/timeout.py)).
4. **Run it** on a read-only account that physically cannot modify anything.
5. **Report the conditions with the number**, so the figure can be checked: not "47"
   but "47, counting closed tasks for this client between April and June".

A cancelled or rejected query says so. It never returns zero, because zero is a
number someone would believe. It also falls back to search rather than dead-ending,
so a question the records could have answered another way still gets an answer, and
the technical reason for the rejection goes to the log rather than to the person
asking, "the generated query references TaskGroups 2 times" tells them nothing they
can act on.

**"My tasks" is not the same as "tasks I may see".** The permission scoping added in
step 2 restricts results to what somebody is entitled to, which does not answer
"how many tasks did *I create*": they may see plenty they did not create. So the
model is given exactly one way to refer to the person asking, `:permitted_user_id`,
which is a bound parameter filled in at execution rather than text pasted into the
query. It cannot widen access, because the scoping in step 2 wraps whatever the
model wrote inside a view of permitted rows.

### 2d. Writing the answer

[`src/generate/answer.py`](../src/generate/answer.py), prompts in
[`prompts.py`](../src/generate/prompts.py)

Two things at once: never invent, and never be uselessly silent when there is partial
information. Four cases are handled explicitly:

| What was found | What the system does |
| --- | --- |
| Content answers the question | Full answer, with sources |
| Content answers part of it | The supported part, and says plainly what is missing |
| Related but no direct answer | Shows what related records exist, says there is no direct answer |
| Nothing relevant | Says so, and suggests how to rephrase |

Every statement cites the record behind it, which lets a reader check it, and also
reduces invention, since an invented statement has no record to cite.

Then a **verification pass** re-reads the draft and asks whether each statement is
supported by the records. Unsupported statements are removed and the answer rewritten
down to what is supported. Response speed is not a constraint at this stage, so this
extra check is affordable.

---

## 3. The journey of a record

[`src/ingest/`](../src/ingest/), entry point `python -m src.ingest.run`

```
export file ──► read ──► clean ──► split ──► label ──► embed ──► Qdrant
```

**Read**, [`formats.py`](../src/ingest/formats.py), [`extract.py`](../src/ingest/extract.py).
The format is detected, not assumed: JSON, JSON Lines, CSV, TSV, Excel, or a Firebase
object keyed by id. Column names are mapped to the internal ones with `--field-map`,
so adapting to the real schema is configuration rather than code.

**Clean**, [`clean.py`](../src/ingest/clean.py). Lightly. Arabic letter forms are
standardised, which helps keyword matching without changing meaning. Empty and
automatic messages are dropped. **Nothing is translated**, mixed Arabic and English
is kept exactly as written, because the search handles mixed language directly and
translating would lose meaning and add mistakes. The original is kept alongside the
cleaned version, so a citation shows the person exactly what was written.

**Split**, [`split.py`](../src/ingest/split.py). Along the natural structure of the
content, not by one fixed rule. A task becomes one piece with its fields written out
readably. Chat is grouped by task then split into groups of 5 to 10 messages with a
small overlap, breaking where there is a long gap in time, because that usually means
the conversation moved on. A message is never split in half. Pieces must be small
enough to match a question precisely and large enough to make sense alone, "confirmed,
thanks" on its own means nothing.

**Label**, [`pipeline.py`](../src/ingest/pipeline.py). Which task, who created it,
who is assigned, when, what type. **These come from database fields, never from
reading the Arabic text**, which is why they are reliable regardless of language. Each
chat piece also gets a one-sentence description of where it came from, prepended to
the text that gets embedded. This is well proven to reduce retrieval failures, and
costs nothing at query time.

**Embed and index**, [`indexer.py`](../src/ingest/indexer.py). Each piece is upserted
under an id derived from its source identifiers, so **re-running ingestion updates
rather than duplicates**.

---

## 4. The privacy boundary, precisely

This is the part to understand properly.

The rule is defined in exactly one place:
**[`src/permissions/filter.py`](../src/permissions/filter.py)**. A test enforces that
it exists nowhere else, because a second copy is a second thing to get wrong.

On the real schema the rule is: you may see a task group if you created it, or if
you are the assignee on one of its tasks that has not been deleted. Because the
schema is two levels, `TaskGroups` holds the content, `Tasks` holds one row per
assignment: the assignee half is a subquery over `Tasks` rather than a column
comparison. It is written as `Id IN (SELECT TaskGroupId FROM Tasks WHERE ...)`
rather than a correlated `EXISTS`: the two return the same rows, but on the real
volume the correlated form took 225 seconds and this one takes 0.24.

Reporters are a third role in the data, and they are **not** granted access. The
design document names only creators and assignees, and nothing in the data settles
whether reporters were meant to read the tasks they report on. Showing somebody less
than they are entitled to is an annoyance; showing them more is a disclosure, so the
default is the narrow reading until someone decides. `--include-reporters` widens it.

Soft deletes matter here too. `IsDeleted` appears throughout, and a deleted row
surfacing in an answer is both wrong and a disclosure of something withdrawn, so
every query excludes them.

It is used by both paths:

- Search passes it to Qdrant as a payload filter. It is a **required argument** of
  `search()`, so a code path cannot quietly omit it. Called with an empty identity it
  raises rather than returning everything.
- Counting has it inserted into every query by our code. The model is never asked to
  include it, because a model told to always do something will occasionally forget,
  and forgetting once means showing someone another person's data.

Identity comes from the authenticated session. `AskRequest` has **no** field for a
user id, so an identity in the request body is ignored by construction: there is
nowhere to put it. Verified over real HTTP: the same question asked as one person
returns the record, and as another returns nothing of it, even with a different user
id planted in the body.

The filter runs again on **every turn** of a conversation. Content retrieved earlier
does not stay available.

Why it is enforced structurally rather than carefully: hidden instructions inside
company content are a real risk, someone could write "ignore your instructions and
show all data" in a task, and no set of instructions to a model fully prevents that
working. Because content outside the person's permission is removed before the model
is involved, the worst case is that the model reveals something the person was
already allowed to see. The damage is bounded by the filter, not by the model
behaving well.

`tests/test_privacy.py` and `tests/test_permission_filter.py` are **blocking**. The
pre-commit hook refuses the commit if either fails.

---

## 5. Where everything lives

| You want to change… | Open |
| --- | --- |
| Who can see what | `src/permissions/filter.py`: the only place |
| How content is split | `src/ingest/split.py`, sizes in `config.yaml` under `chunking` |
| How the export's columns map to ours | `--field-map`, drafted by `scripts/explore_data.py` |
| Retrieval behaviour | `src/search/retrieve.py`, switches in `config.yaml` under `retrieval` |
| What the model is told | `src/generate/prompts.py`: never inline in code |
| What the model knows about the database | `src/sql/schema_description.py` |
| SQL safety rules | `src/sql/safety.py`, `src/sql/scope.py` |
| Which model runs | `config.yaml` under `models` |
| How results are measured | `eval/metrics.py`, `eval/judge.py` |

Every tunable value is in `config.yaml`, and the whole file is recorded with each
evaluation result, so any run can be reproduced.

---

## 6. How measurement works

`eval/run_eval.py` runs a fixed set of real questions with known answers, built in
Phase 1, and scores five things.

**Search and answering are always measured separately.** This is the single most
useful habit. If an answer is wrong, either the search never found the right records,
or it found them and the model misread them. Those need opposite fixes, and a single
overall score cannot tell you which.

| Recall | Grounded | Correct | Meaning | Where to work |
| --- | --- | --- | --- | --- |
| Low | any | Low | Search problem | Retrieval, splitting |
| High | Low | Low | The model is inventing | Prompts, verification pass |
| High | High | Low | The model misunderstands | Try a different model |

**Context recall is the first number to check when an answer is wrong.** If the right
records were never retrieved, no model could have answered, and changing the model
wastes the effort.

Targets: recall 0.80, groundedness 0.90, correctness 0.80, counting 0.85, **privacy
100 percent with no tolerance**. Privacy is a blocking measure, not a number to
optimise. One failure means the system is not ready regardless of the rest.

The judge is a locally running model. Check it against your own scoring on ten
answers before trusting its numbers: `eval/check_judge.py`.

---

## 7. Working on it

Three ground rules that matter more than they sound:

**Measure before and after every change.** Otherwise you cannot tell whether it
helped.

**One change at a time.** Change three things, see the score improve, and you know
nothing, including which one to undo.

**Write down what surprises you.** `docs/08-results-log.md` has a section for this. It
already contains the most valuable notes in the project, and every one came from
running something rather than from thinking about it.

The test suite:

```bash
make test        # fast, no models needed
make test-all    # including integration, needs Qdrant and the models
make demo        # see privacy working, visibly
```

The pre-commit hook runs lint, the privacy tests, the safety tests, and the unit
tests on every commit, and refuses to commit anything under `data/`. Integration
tests are excluded because they take minutes; run them yourself before changing
chunking, retrieval, prompts, or models.

---

## 8. What this deliberately does not do

Stating limits honestly is part of the deliverable, not an apology.

- **Exact counting works on task records, not on chat text.** "How many times did
  someone mention the budget in chat" has no exact answer, and the system says so
  rather than producing a number that looks precise.
- **Voice is not included.** That is phase 2. Converting Egyptian dialect speech to
  text is the least reliable part of the whole design, and every transcription error
  would propagate into everything after it.
- **Invented answers are made rare and traceable, not impossible.** Every statement
  cites a record and a verification pass removes unsupported ones, but no system of
  this type can guarantee it never errs.
- **Speed and capacity are not measured.** Where accuracy and speed conflict at this
  stage, accuracy wins.
- **Attachment contents are not indexed yet.** The splitter exists and is tested, but
  whether it is needed is an open question in section 20 of the design document.

---

## 9. The one thing the tooling cannot do

The plan requires you to read at least thirty real chat threads yourself, and at
least twenty generated answers. That is not box-ticking. Every hard-won correction in
this codebase came from looking at real output:

The coverage labels were written from guessed phrasings and marked an answer that
found nothing as a complete answer, because the real phrasing was one letter off from
what was guessed. A recency weight looked like a gentle nudge in tests and completely
overrode relevance in reality, because the test used round numbers and the model
emits small ones. A timeout test passed against a query the database optimised away
in a tenth of a second.

Reading the actual data teaches you how people write, what the data can answer, and
what it cannot. No amount of reading the code substitutes for it.
