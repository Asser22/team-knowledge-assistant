# Phase checklist

Appendix I of the implementation plan, with the current state of each phase.

| Phase | Complete when | State |
| --- | --- | --- |
| Setup, section 4 | Environment gate passes | **Done.** `python -m scripts.check_setup` verifies it |
| 0. Data exploration | Permission fields identified. 30 real threads read. Summary written | **Mostly done.** Schema understood and `docs/phase0-data-summary.md` written with every figure verified. Permission fields identified. Reading 30 threads is still outstanding, and there is no chat to read yet |
| 1. Test set | 50 or more questions with verified answers and evidence identifiers | **Done.** `eval/testset.json` holds 55 questions written against real records; `python eval/validate_testset.py` passes every gate criterion |
| 2. Ingestion | Pieces correctly labelled. Payload indexes created. Re-run causes no duplicates | **Done on real data.** 400 task groups to 417 pieces in ~80s, re-run causes no duplicates, citations name the real source |
| 3. First answers | End to end path works. Baseline recorded | **Done.** Path works end to end on real data in Arabic, English and mixed; baseline recorded in `docs/results-log.md` |
| 4. Privacy | All privacy tests pass. Filter in one place. Search cannot run unfiltered | **Verified on real data.** Privacy pass rate 1.00 across the measured test set; every retrieved piece in the demonstration checked back against the database independently; two identities return disjoint results |
| 5. Search accuracy | Context recall 0.80 or above. Each technique measured separately | **All six techniques implemented, each with its own switch in `config.yaml`.** Measurement needs the test set |
| 6. Counting | Counting accuracy 0.85 or above. All safety tests pass | **Safety tests pass and the schema description now describes the real database.** Scoping verified per identity on real data. Accuracy needs the test set |
| 7. Grounding | Groundedness 0.90 or above. Citations on every answer | **Code done.** Measurement needs the test set |
| 8. Model comparison | Two or more models compared identically. Decision recorded with numbers | **Tooling ready:** `eval/compare_models.py` enforces identical conditions. Needs the test set, and Fanar-1-9B still to pull |
| 9. Full data | All targets met on full data. Privacy re-verified | **Not started.** The Step 3 remedies are ready as config levers: more candidates before re-ranking, and `recency_weight` for preferring recent content |
| 10. Demonstration | Demonstration prepared. Results summary written. Limits stated | **Demonstration runs on real data:** `scripts/demo_poc.py`, documented in `docs/poc-demo.md`, covering dialect, mixed language, counting, an unanswerable question and the privacy comparison, with limits stated on screen. The results summary still needs real numbers from the test set |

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
- [ ] You have read at least 30 real chat threads yourself — **not possible yet.**
      The dump contains no chat. Do this when the Firebase export arrives; task
      commentary is not a substitute, because it is not how people write to each other

The last point is not optional. Reading real conversations teaches you how people
write, what questions the data can answer, and what it cannot.

## Phase 1 gate, section 7.4

- [x] At least 50 questions exist — 55
- [x] Every question has a verified correct answer, read from the record it comes from
- [x] Every search question has evidence identifiers
- [x] At least 5 privacy tests exist with two distinct identities — 5, using 4352 and
      4371, each naming the exact task groups that must not be returned. That those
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

Now checked against the real data: 400 task groups produce 417 pieces, every piece
carries its labels, re-running produces no duplicates, and citations name `task_db`
rather than a chat export that does not exist.

## Phase 4 gate, section 10.2

- [x] All privacy tests pass
- [x] Search cannot be called without a filter
- [x] The filter function exists in exactly one place in the codebase
- [x] Tests run automatically

This is a blocking phase. Do not proceed with any failing privacy test.

## Phase 6 gate, section 12.2

- [ ] Counting accuracy at 0.85 or above (needs the test set)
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
