# Operations and security

The implementation plan covers building and measuring the proof of concept. This
covers the design document's requirements for *running* it, sections 14.3, 14.5 and
16.5, which the plan does not, and which are not the same thing.

**Read the scope line first.** The proof of concept is a small test with a few people
checking whether the answers are correct. Several controls below are deliberately not
in place yet, and that is correct for this stage. What is not acceptable is
mistaking this state for one where real employees can use it.

---

## What is in place, and what is not

Design document 14.3 lists the standard controls. Their real state:

| Control | State | What is still needed |
| --- | --- | --- |
| Login from the existing TaskedIn system | **Not connected.** `src/api/auth.py` refuses every request unless development auth is explicitly enabled | The session integration. Section 20 asks how the application identifies the user |
| Read-only access on every connection | **Enforced in code**, and `check_setup` verifies the database account by attempting a write | The `chatbot_ro` account itself, created with the real database. Generate the exact statements with `python -m scripts.print_grants`, which reads the allow list from config so the two cannot drift: the hand-written version in `docs/05-setup.md` had been granting tables that do not exist |
| Activity logs: who asked what, what was retrieved, what ran | **Done.** Every field of Appendix G, tested | Rotation and retention, below |
| No company data leaves the environment | **Done.** All models local; a test asserts the log directory is inside `data/` | Keep it true. Any new dependency that phones out breaks it |
| Encrypted connections, including between internal services | **Not in place.** Everything is plain HTTP on localhost | TLS between the application, Qdrant, and the database when they stop sharing a host |
| Encrypted storage for the database, index, backups and logs | **Not in place** | Disk encryption on the server. The search index holds company content in small pieces, so **if it leaked it would be as serious as the database leaking** |
| Passwords and keys in a secrets manager | **Partly.** Credentials are in `.env`, which is git-ignored, never in code or `config.yaml` | A real secrets manager before production. `.env` on a shared server is not one |

---

## Running it, design document 16.5

### Services

`docker-compose.yml` runs Qdrant. Ollama runs as its own service. `make services`
starts both and waits for Qdrant to respond.

### A scheduled job to update the data regularly

Ingestion is incremental by design: after the first full run, `--since` processes only
what changed. Nothing schedules it yet, because the update cadence depends on how
often the real data changes, which Phase 0 will tell you.

When you know, the job is one line. As cron:

```cron
# Every night at 02:00, pick up whatever changed in the last day.
0 2 * * * cd /srv/taskedin-chatbot && .venv/bin/python -m src.ingest.run \
    --tasks-file /srv/exports/tasks.json \
    --since "$(date -d yesterday +%Y-%m-%d)" >> data/logs/ingest.log 2>&1
```

Two things to get right. It must **not** use `--full-rebuild`, or every run re-embeds
everything. And it must not overlap with itself: a long run and the next start
together will both write the same pieces. Wrap it in `flock` if the run approaches
the interval.

### Backups of the task database and the search index

The task database is TaskedIn's own and presumably already backed up, **confirm that
rather than assume it**. The search index is not:

```bash
# Qdrant snapshot, while it is running
curl -X POST http://localhost:6333/collections/taskedin_content/snapshots
# then copy it off the machine, encrypted
```

A lost index is recoverable by re-ingesting, so the reason to back it up is time, not
data: a full re-embed of seven years takes hours. **A backup of the index contains
company content and needs the same protection as the database.**

### Monitoring

Two things need watching, per 16.5: that the model server is running, and that the
data update job completed.

`GET /health` answers the first, and reports the second:

```json
{"status": "ok", "qdrant": "ok", "model": "ok", "database": "ok",
 "indexed_pieces": 12345, "last_ingestion": "2026-08-13T02:04:11Z"}
```

`last_ingestion` is the real completion time of the last run, read from the state
file that ingestion writes: not inferred from the index. Alert when `status` is not
`ok`, or when `last_ingestion` is older than the schedule allows. An ingestion job
that has been silently failing for a week is the failure mode worth catching: the
system keeps answering, just increasingly out of date, and nothing looks wrong.

---

## Logs

Logs contain company content. Design document 14.3 and Appendix G.3 both require them
to be protected like the data itself, which the code enforces by writing them inside
`data/`, git-ignored, never to an external logging service. A test asserts this.

**Rotation and retention are not implemented.** One file per day accumulates
indefinitely in `data/logs/`. Before real use, decide:

- **How long to keep them.** They are the audit trail for who saw what, so there is a
  reason to keep them, and they are personal data under Egyptian law, so there is a
  reason not to keep them forever. That is a decision for whoever owns the data
  protection obligations, not a technical one.
- **Rotation**, once decided. `logrotate` on the daily files is sufficient; nothing in
  the code needs changing, since each day is already its own file.

---

## When something is broken

Every failure below says what failed rather than making a statement about the data.
That distinction is the whole of this section: an answer like "the records do not
contain that number", produced by a system that never reached the records, is
indistinguishable from a real answer and is how the worst answers this system has
given were produced.

| What is wrong | What a person asking sees | Where to look |
| --- | --- | --- |
| No database configured | the task database is not available, so no count can be produced | `TASKEDIN_DB_URL` |
| Database unreachable | the task database could not be reached | file path, permissions, server |
| Database has no statistics | counts are slow and may be cancelled | `sqlite3 data/taskedin.db "ANALYZE;"` |
| Vector store down | the search index is not available | `curl -s localhost:6333/readyz` |
| Collection name wrong | the collection *name* does not exist | `collection` in `config.yaml` |
| Language model slow or absent | this question was not answered, with the reason | `ollama ps` |
| Neither service present | this system has nothing to read | both of the above |

`GET /health` reports each service separately and the overall verdict is `degraded`
unless all three are `ok`. The database check covers the statistics, because a database
with none connects perfectly and then fails every counting question by timing out.

Two things deliberately do **not** produce a failure message, because they are ordinary
and the fallback is correct:

- A generated query that is rejected or invalid. The service is there and one query
  was wrong, so the question falls through to searching the records, which is a worse
  answer rather than no answer.
- A search question asked with no database configured. Search does not need one.

The request log records which of the query corrections were applied, under
`sql_corrections`, alongside the query the model wrote and the query that ran. Without
that, a rewritten query cannot be told apart afterwards from the one the model
produced.

---

## Egyptian data protection law, design document 14.5

Employee names, chat messages, and voice recordings are personal data. The
regulations were issued in late 2025 with enforcement expected during 2026.

Running everything on our own servers removes the cross-border transfer question
entirely, which is the hardest obligation to satisfy and the main reason the design
is built this way. The rest are company-level obligations, not properties of this
codebase:

- Use limited to a stated purpose
- A registered data protection officer
- Breach reporting within 72 hours
- A licence before transferring personal data outside the country

**Section 20 of the design document lists "who is responsible for the company's data
protection obligations" as an open question. It is still open.** Answer it before real
employees use this, not after. The relevant technical facts, when someone asks: no
data leaves the environment, no model is trained on company content, every request is
logged with who asked and what was retrieved, and access is limited to what each
person could already open.

---

## Why a search takes two minutes here and would not on a server

Timed stage by stage on the demonstration machine, a search question spends 45 seconds
retrieving and 66 generating. The retrieval half is the part that does not belong: on a
machine with room it is a second or two, because it is an embedding, a vector lookup and
a re-rank over sixty candidates.

The cause is memory rather than the work. The language model holds 9.9 GB of unified
memory, the embedding model and the re-ranker are resident beside it, and the machine
has sixteen. Every process outside them totals five. `vm_stat` during a search shows
under twenty megabytes free and swap counted in the hundreds of millions of pages, which
is the paging `config.yaml` warns about beside the `keep_alive` setting.

Releasing the language model between calls, by setting `keep_alive: "0"`, moves
retrieval from 45 seconds to 28 and a whole search from 111 to 90. It costs about five
seconds on every counting question, which is the larger share of what anybody asks, so
it is left at Ollama's own default here. It is worth setting on a machine where search
is the common case.

None of this is a fault in the retrieval, and none of it appears on a server with enough
memory to hold all three models at once. It is the one number in this system that is
about the hardware rather than about the design, and it is the number a bigger machine
fixes for free.

## Before real employees use this

A short list, in order of how much it would hurt to skip:

1. **Connect the real login.** Until then the identity comes from a header, which is
   a development convenience and nothing more. `TASKEDIN_DEV_AUTH` must never be set
   on a real deployment; without it the API refuses every request, which is the
   correct default.

   Two routes exist only for that mode and go away with it. `GET /identities` lists
   who the chat page offers to ask as, and answers 404 unless development auth is on:
   it discloses nothing that mode does not already allow, since a caller who can set
   the header can already name any identity, but with a real session there is one
   identity, the caller's own, and nothing to list. `POST /ask/stream` is the same
   answer as `POST /ask` with the stages narrated, and carries the same identity rule.
2. **Create the read-only database account** and confirm `check_setup` reports it as
   read-only. Partly closed already: the connection is now opened read-only by the
   driver, so on SQLite a write is refused by the database rather than only by our own
   blocklist. That is the second line of defence, not the first. The account is still
   the thing that matters on SQL Server, where read-only is a grant rather than a
   connection flag, and where the credentials should not hold write permission in the
   first place. See `src/sql/connect.py`.
3. ~~**Re-run the privacy tests against the real data.**~~ **Done.**
   `python -m eval.privacy_at_scale` takes every identity that appears as a creator or
   an assignee, 1,491 of them, and compares what the permission scope returns against
   what the rule says it should. Both directions, because a filter can fail by showing
   too much or by hiding too much, and only the first is a breach while both are
   faults. Result: none seeing too much, none seeing too little.

   The rule is written out in that file rather than imported from the code under test,
   so a change to the scoping cannot quietly change the thing it is measured against.
   Re-run it after any change to `src/sql/scope.py` or `src/permissions/`.
4. **Answer the data protection ownership question.**
5. **Turn on disk encryption** and move credentials out of `.env`.
6. **Schedule ingestion, back up the index, and alert on `/health`.**
7. **Decide log retention.**

Items 1 and 2 are blocking and both need infrastructure this project does not
control: an identity provider and a database account. Item 3 is done. Nothing about
the proof of concept's measured accuracy changes whether the rest are.
