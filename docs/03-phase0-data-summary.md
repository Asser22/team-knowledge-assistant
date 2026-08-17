# Phase 0: what the sample data actually contains

Written 16 August 2026 from `scriptAI.sql`, the sample export. This is the summary
section 6.2 of the implementation plan asks for, and it is the document every later
decision depends on.

**Short version.** The data is real, large, and genuinely Arabic — 77 percent of task
content contains Arabic, which is the premise the whole design rests on and it holds.
But the shape is materially different from what the design document assumed, in five
ways that change code, and one of them changes the privacy rule itself.

---

## 1. What arrived

| | |
| --- | --- |
| Format | Microsoft **SQL Server** script, UTF-16 little-endian, CRLF |
| Size | 1.3 GB (683 MB once converted to UTF-8) |
| Database | `TaskedInLiveV2` |
| Tables | 8 |
| Contains | Tasks only. **No chat, no users** |
| Exported | 16 August 2026, 09:45 |

The eight tables and their rows:

| Table | Rows | What it is |
| --- | ---: | --- |
| `Tasks` | 402,644 | One row per **assignment** of a task group to a person |
| `TaskGroups` | 172,062 | The task itself: title, description, dates, creator |
| `TaskHistories` | 114,942 | Audit trail of changes |
| `TaskGroupTodoList` | 9,808 | Checklist items within a task |
| `TaskGroupAttachments` | 7,616 | Files attached to tasks |
| `TaskGroupReporters` | 676 | Extra people attached to a task |
| `TaskHistoryTypes` | 10 | Lookup: "Task Created", "Description Modified", … |
| `TaskStates` | 8 | Lookup: New, Completed, In Progress, … |

---

## 2. The five differences that matter

### 2.1 A task is two tables, not one

The design document (Appendix A) assumed one `tasks` table with an `assignee_ids`
list. The reality is a two-level model:

```
TaskGroups  ← the task: Title, Description, DefinitionOfDone, creator, dates
    │
    └── Tasks  ← one row per assigned person: AssigneeId, state, progress, rating
```

172,062 task groups produce 402,644 assignments, an average of **2.35 people per
task**, and one task group has 399. 22,872 groups have more than one assignee.

This is a better fit for the design than a flat table would have been — the content
lives in one place and permissions come from the rows beneath it — but every field
name and both joins are different from what the code assumes today.

### 2.2 There is a third kind of access: reporters

The design document, section 13.1, states the rule as: *"A task can be seen by the
person who created it and the people assigned to it. Nobody else."*

The data has a third category. `TaskGroupReporters` attaches 144 distinct people to
446 task groups, separately from creator and assignee.

**This changes the privacy filter**, which is the single most important piece of code
in the project. The rule becomes:

> A task group is visible to its creator, to anyone assigned to any of its tasks, and
> to anyone listed as one of its reporters.

Reporters are rare — 446 groups out of 172,062, about a quarter of one percent — but
rare is not the same as unimportant. Omitting them means those people are told
nothing about work they are attached to. Inventing them means showing work to people
who should not see it. **This needs confirming with whoever owns the product before
the filter is written**, because the data alone cannot tell us whether a reporter is
meant to have read access.

### 2.3 There is no chat here, only links to it

No message text is in this dump, which is expected: the design says chat lives in
Firebase. What is here are the keys, and they are **inconsistent**:

| Column | Populated | Format |
| --- | ---: | --- |
| `TaskGroups.TaskGroupChatId` | 94,254 of 172,062 (55%) | Often just the row id as text, e.g. `'2640'` — 16,501 are exactly that |
| `Tasks.TaskChatId` | 29,295 of 402,644 (7%) | A different scheme entirely, e.g. `'TaskedInV2-77198-5b323138-1f52-…'` |

Two things follow. **Nearly half of task groups have no chat id at all**, so for those
the only content is the task text. And there are two different identifier schemes,
so linking chat to tasks needs both, and needs the Firebase export to confirm which
key its messages actually carry.

Design document 6.2 calls the chat-to-task link the fact that "makes the whole
project significantly easier". It holds, but it is looser than assumed and cannot be
verified until the Firebase export arrives.

### 2.4 `CreationDate` cannot be used as the creation date

It is **null in 58,373 task groups**, and where present it only spans 1 January to 16
August 2026 — clearly reset or backfilled at some point.

`StartDate` is populated on every row and spans **6 November 2011 to 16 August 2026**.

That is the field to use for "when did this happen", and it means the history is
about **15 years, not the 7 the design document assumed**. Volume by year:

| Year | Task groups |
| --- | ---: |
| 2019 | 7,437 |
| 2020 | 12,294 |
| 2021 | 29,038 |
| 2022 | 10,060 |
| 2023 | 3,382 |
| 2024 | 16,696 |
| 2025 | 57,682 |
| 2026 | 35,471 |

Most of the data is recent, which is convenient: the questions people ask are
probably about recent work too.

### 2.5 There is no client, and content lives in more fields than expected

**No client field exists.** `ProjectId` is populated on only **88 rows of 172,062**.
The design document's worked examples lean on client names ("closed tasks for this
client between April and June"), and the schema description given to the model lists
a `client` column. Neither is supportable. Questions about clients will have to be
answered from the text, not from a column.

Content is spread wider than Appendix A assumed:

| Field | Populated | Note |
| --- | ---: | --- |
| `TaskGroups.Title` | 172,062 (100%) | Average 23 characters |
| `TaskGroups.Description` | 155,708 (90%) | Average 312, max 6,471 characters |
| `TaskGroups.DefinitionOfDone` | 110,474 (64%) | **Not in the design document at all** |
| `Tasks.StateReason` | 202,695 | Why a task moved state. **Not in the design document** |
| `TaskGroupTodoList.TodoText` | 9,808 | Checklist items |
| `Tasks.RateReason` | 101 | Rare |

`DefinitionOfDone` and `StateReason` together are a large body of real content that
the current ingestion would simply not index. `StateReason` in particular explains
*why* things happened, which is exactly what the design's example questions ask.

---

## 3. Language: the design's premise holds

Sampled 3,000 records per field.

| Field | Arabic only | English only | Mixed | Arabic-dominant |
| --- | ---: | ---: | ---: | ---: |
| Title | 71% | 26% | 3% | 0% |
| Description | 41% | 49% | 7% | 3% |
| StateReason | 0% | **100%** | 0% | 0% |

**77 percent of task content contains Arabic.** Titles are overwhelmingly Arabic;
descriptions are split with a substantial mixed portion. This is exactly the
situation the design was built for, and it validates choosing BGE-M3 for its Arabic
score and Gemma-3 for dialect.

`StateReason` being entirely English is worth noting: it appears to be selected from
a fixed list rather than typed freely.

Three real descriptions were read and characterised here. They are **not quoted**,
because they name employees and describe specific client work; what matters for the
design is their shape, not their content. Read them yourself in the database, or in
the version of this file kept on the working machine.

| What it was | The shape, which is the part that matters |
| --- | --- |
| A recurring daily report | Pure Egyptian dialect, two colleagues named in the middle of the sentence, one instruction spanning a single unpunctuated line. No structure to parse — the meaning is entirely in the prose |
| An operations task about hardware in two countries | Dialect again, with the same noun repeated in different grammatical positions. A keyword search on the root form alone would miss most of it |
| A change to a mobile application | **The mixed case the design worries about:** Arabic sentence structure with English product and platform names sitting inline, untransliterated |

That third shape is the one to design for. Keyword search finds the Latin product and
platform names exactly; meaning-based search has to handle the Arabic around them.
Running both together, which is what the system does, is the right answer here — and
it is why `use_hybrid` is on and why it is worth measuring on its own.

---

## 4. Status values are different

The schema description currently tells the model the statuses are
`open, in_progress, blocked, closed, cancelled`. The real ones, with volumes:

| Id | Title | Tasks |
| ---: | --- | ---: |
| 1 | New | 221,931 |
| 2 | Completed | 167,583 |
| 4 | Ended | 12,142 |
| 8 | Rejected | 496 |
| 7 | Waiting for approve | 350 |
| 3 | In Progress | 108 |
| 6 | Cancelled | 34 |
| 5 | Draft | 0 |

Note that status is an **integer foreign key**, not a string, so counting questions
need a join to `TaskStates`. And "closed" does not exist — the equivalent is
**Completed**, with **Ended** as a separate thing that needs explaining by someone who
knows the product. Getting this wrong makes every "how many did we close" answer
wrong.

Also note the shape: only 108 tasks are "In Progress" against 221,931 "New". Either
the state is not maintained, or "New" means something broader than it sounds.

---

## 5. Data quality

**Soft deletes.** Every table has `IsDeleted`. 6,224 task groups and 13,337 tasks are
deleted. **These must be excluded everywhere** — from indexing, from search, and from
counting. A deleted task appearing in an answer is both wrong and potentially a
disclosure of something withdrawn on purpose.

**Users are absent.** There is no users table, so we have `AssigneeId = 20575` and no
name. The privacy filter works on ids and is unaffected, but citations and "who said
what" will show numbers unless a user export is provided. 389 creators, 1,453
assignees, 144 reporters appear in the data.

**Subtasks are the norm, not the exception.** 154,871 of 172,062 task groups have a
`ParentTaskGroupId`. There is a real hierarchy here (`ParentPath`, `DepthLevel`,
`HeadParentTaskGroupId`) that the design document does not mention. Worth
understanding before splitting, since a subtask's context may live in its parent.

**Voice is negligible.** Only 1,098 task groups have a `SoundDescription`, and it is a
file path such as `/Uploads/Attachments/8656271430recorded_audio.mp3`, not audio.
Voice is phase 2 regardless, and at 0.6 percent it is clearly the right call to defer.

**Attachments.** 7,616 rows, with `FileName`, `ContentType` and `FilePath`. The files
themselves are not in this export.

---

## 6. What this means for the documents we have

| Document | Change needed |
| --- | --- |
| `src/sql/schema_description.py` | **Rewrite entirely.** Wrong table names, wrong columns, wrong status values, and it promises a `client` column that does not exist. This has more effect on counting accuracy than any other single choice |
| `src/permissions/filter.py` | **Extend to three roles**, once reporters are confirmed. Currently creator plus assignee only |
| `src/ingest/extract.py` | Needs a SQL Server source that joins TaskGroups to Tasks, rather than reading one flat table |
| `src/models.py` | `status` is an integer key needing a join; there is no `client`; `DefinitionOfDone` and `StateReason` should be carried |
| `docs/02-how-it-works.md` | The permission section states the two-role rule. Update once reporters are settled |
| `config.yaml` | `sql.allowed_tables` lists `tasks, task_assignees`. Should be `TaskGroups, Tasks, TaskGroupReporters, TaskStates` |
| The design document | Section 13.1's rule is incomplete, 6.3's "seven years" is nearer fifteen, and the client-based examples in 10.1 are not answerable |

---

## 7. Questions that need a human answer

These cannot be settled from the data, and each one blocks something:

1. **Are reporters meant to have read access?** Blocks the privacy filter, which
   blocks everything else. *(Design document section 20 asks a related question about
   whether parts of a task should be hidden even from people on it.)*
2. **What is the difference between "Completed" and "Ended"?** Blocks counting
   questions about finished work, which is most of them.
3. **Why is "In Progress" only 108 rows?** If the state is not maintained, questions
   about what is in progress cannot be answered from it.
4. **Is there a users export?** Without it, answers cite user 20575 rather than a
   name.
5. **Which chat id does Firebase actually key on**, and what about the 45 percent of
   task groups with no chat id?
6. **Should deleted records be excluded entirely?** Assumed yes; confirm.

---

## 8. What is already done

- The dump is loaded into SQLite at `data/taskedin.db`, all 8 tables, every row
  accounted for, with indexes on the permission and join columns.
- `scripts/load_sqlserver_dump.py` does the conversion and can be re-run.

One thing worth recording, per ground rule 6. The first version of that loader read
the file line by line and reported success while **silently dropping 68,384 of
172,062 task groups** — 40 percent of the content table. Task descriptions contain
line breaks, so a single `INSERT` spans many lines, and every one of those was
skipped. It was caught only by comparing the loaded row count against the number of
`INSERT` statements in the file. Any loader for this data must be checked that way.
