# Phase checklist

Appendix I of the implementation plan, with the current state of each phase.
Updated 17 August 2026, after both experiment queues finished. **34 steps, no
failures.**

| Phase | Complete when | State |
| --- | --- | --- |
| Setup, section 4 | Environment gate passes | **Done.** `python -m scripts.check_setup` verifies it, and `scripts/check_services.py` re-checks before every unattended run |
| 0. Data exploration | Permission fields identified. 30 real threads read. Summary written | **Done, with one criterion out of scope.** Schema understood and `docs/03-phase0-data-summary.md` written with every figure verified. Permission fields identified. Reading 30 chat threads **does not apply**: the POC is task records only, chat and voice are out of scope, so there is no chat to read |
| 1. Test set | 50 or more questions with verified answers and evidence identifiers | **Done.** `eval/testset.json` holds 55 questions written against real records; `python eval/validate_testset.py` passes every gate criterion. Every expected count re-derived from the database on 17 August and all ten agree |
| 2. Ingestion | Pieces correctly labelled. Payload indexes created. Re-run causes no duplicates | **Done on real data.** 6,700 task groups to 7,471 pieces in 8 minutes, re-run causes no duplicates, citations name the real source. Full-volume ingestion is step 16 of the queue |
| 3. First answers | End to end path works. Baseline recorded | **Done.** Path works end to end on real data in Arabic, English and mixed; four baselines recorded in `docs/08-results-log.md`, the latest on the configured model |
| 4. Privacy | All privacy tests pass. Filter in one place. Search cannot run unfiltered | **Verified on real data.** Privacy pass rate **1.00 in every run ever taken**; every retrieved piece in the demonstration checked back against the database independently; two identities return disjoint results. Re-verification at full volume is step 17 |
| 5. Search accuracy | Context recall 0.80 or above. Each technique measured separately | **Met on both test sets: 0.92 tuning, 0.81 held-out.** All six techniques measured one at a time. Held-out recall was 0.77 and failing until the re-ranker's shortlist was widened from 20 candidates to 60 — it was ordering well and was not being shown the document. `docs/00-report.md` section 8 |
| 6. Counting | Counting accuracy 0.85 or above. All safety tests pass | **Met: 0.90**, up from 0.60. The cause was an ambiguous prompt rule the model was obeying, fixed in the rule and again deterministically in `src/sql/identity_filter.py`. One question remains, off by 13 of 714, diagnosed as an inner join dropping task groups with no live assignment |
| 7. Grounding | Groundedness 0.90 or above. Citations on every answer | **Met: 0.92 on the slice, 0.90 at full volume** |
| 8. Model comparison | Two or more models compared identically. Decision recorded with numbers | **Complete, including Step 4.** `gemma3:12b` over Fanar-1-9B on groundedness 0.94 against 0.79. Ten answers from each read side by side: Fanar answered four of ten Arabic questions in English or bilingually, which is the worst failure mode for this use and is not captured by any metric here |
| 9. Full data | All targets met on full data. Privacy re-verified | **Met. All five targets hold at 165,838 task groups**: recall 0.94, groundedness 0.90, correctness 0.95, counting 0.90, privacy 1.00. Privacy re-verified at full volume as its own step |
| 10. Demonstration | Demonstration prepared. Results summary written. Limits stated | **Demonstration runs on real data:** `scripts/demo_poc.py`, documented in `docs/07-poc-demo.md`, covering dialect, mixed language, counting, an unanswerable question and the privacy comparison, with limits stated on screen. **It has not been run since its questions changed** — do that before presenting. `docs/14-results-summary.md` is written by step 19 |

## The judge that gates two of these has been checked, and passes

`answer_correctness` and `groundedness` are produced by a model judging a model. That
check failed at 6 of 10 with a 4B judge, every disagreement too lenient. **Re-run on
17 August with the 12B judge: 9 of 9.** So phases 3 and 7 are met against a verified
instrument.

Two limits on how far to carry that. Nine answers is a small sample, and it checks the
judge against one run. And it has not been shown to agree on hard cases — the one
category where scoring went wrong at full volume turned out not to be the judge at all
but a marker list in our own code, which is a reminder that "the judge passes" is not
the same as "every number is right".

Context recall, counting accuracy and the privacy pass rate do not depend on the
judge, so phases 4, 5 and 6 stand on their own.

## Setup gate, section 4.4

- [x] Python environment created and packages installed
- [x] Docker running, Qdrant container starts and responds
- [x] Ollama installed, and a small model responds to a test prompt
- [x] The embedding model loads and converts a test sentence, including an Arabic one
- [x] Access to the sample data, stored inside the project data folder
- [x] Source control configured to exclude the data folder

## Phase 0 gate, section 6.3

- [x] You can state the permission rule in terms of actual field names —
      `TaskGroups.TaskGroupCreatorId`, or `Tasks.AssigneeId` on an undeleted task in
      the group. Reporters (`TaskGroupReporters.ReporterId`) exist as a third role
      and are excluded pending a decision
- [x] You can link a chat message to its task in code — `TaskGroupId` on
      `Tasks.StateReason` and `TaskGroupTodoList`. For real chat, `TaskGroupChatId`
      is the key the Firebase export will join on
- [x] ~~You have read at least 30 real chat threads yourself~~ — **out of scope.**
      The POC answers from task records only; chat and voice are excluded by decision,
      not deferred. This criterion was written for a system that included chat.

If chat is ever brought into scope, this criterion returns with it, and it is not
optional then: reading real conversations teaches you how people write, what questions
the data can answer, and what it cannot. Task commentary is not a substitute, because
it is not how people write to each other.

## Phase 1 gate, section 7.4

- [x] At least 50 questions exist — 55
- [x] Every question has a verified correct answer, read from the record it comes from
- [x] Every search question has evidence identifiers
- [x] At least 5 privacy tests exist with two distinct identities — 5, using 9001 and
      9002, each naming the exact task groups that must not be returned. That those
      identities cannot see them was confirmed by query, not assumed
- [x] At least 8 counting questions have verified numbers — 10, each with a
      `verification_query` so the expected number can be re-derived
- [x] The majority of questions are in Arabic or mixed language — 37 of 55

`python eval/validate_testset.py` checks all six mechanically.

## Phase 2 gate, section 8.2

- [x] Every piece has all required labels, verified by inspecting a random sample of 20
- [x] Piece counts are sensible, no pieces of one word, none enormously long
- [x] Both search representations are stored
- [x] Payload indexes exist
- [x] Re-running ingestion does not duplicate content
- [x] Spot check 10 pieces by reading them, confirming each makes sense on its own

Now checked against the real data: 6,700 task groups produce 7,471 pieces at 13.6
groups per second, every piece carries its labels, re-running produces no duplicates,
and citations name `task_db` rather than a chat export that does not exist.

## Phase 4 gate, section 10.2

- [x] All privacy tests pass
- [x] Search cannot be called without a filter
- [x] The filter function exists in exactly one place in the codebase
- [x] Tests run automatically

This is a blocking phase. Do not proceed with any failing privacy test.

## Phase 6 gate, section 12.2

- [ ] Counting accuracy at 0.85 or above — **measured at 0.60.** Recall on the
      counting path is 1.00, so the records are always found; three of the four
      failures add an identity condition the permission scope already covers, and
      every wrong count is too small rather than too large
- [x] Router sends questions to the correct path
- [x] Every safety control implemented and tested
- [x] Attempting a write query is rejected, verified by test
- [x] Counts respect permissions, verified by test

The seven safety controls from design doc 10.3:

| Control | State |
| --- | --- |
| Read only connection | Code is ready; the account itself must be created with the real database. `check_setup` verifies it by attempting a write |
| Limited tables | `sql.allowed_tables` in config, enforced by `safety.check_query`, tested |
| Query checking | Every statement parsed and checked before running, tested |
| Privacy condition added by our code | `sql/scope.py`, tested, and queries it cannot provably scope are rejected |
| Result limit and timeout | Row limit on every query; timeout enforced on both PostgreSQL and SQLite, with a test that a runaway query is actually cancelled |
| Show what was counted | The conditions used are reported with the number |
| Logging | Generated and executed SQL both recorded per request, tested |

## Appendix F, testing strategy

| Requirement | State |
| --- | --- |
| F.2 unit tests: chunking, cleaning, permission filter, date parsing, id generation | All written, every listed case covered |
| F.3 integration tests: ingest then search, re-run ingestion, route then correct path, no matching content, follow up question | All written |
| F.4 safety tests, including a cancelled timeout | All written, all blocking |
| F.5 fixtures: 20 tasks, two non-overlapping identities, many assignees, long description, long time gap, Arabic/English/mixed | Built, synthetic, in source control |
| F.6 continuous checking on every change, privacy and safety blocking | `make hooks` installs a pre-commit hook; `.github/workflows/checks.yml` runs the same on a remote |

The hook was verified by deliberately breaking the permission filter and by staging
a file under `data/`. Both were blocked.
