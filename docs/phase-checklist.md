# Phase checklist

Appendix I of the implementation plan, with the current state of each phase.

| Phase | Complete when | State |
| --- | --- | --- |
| Setup, section 4 | Environment gate passes | **Done.** `python -m scripts.check_setup` verifies it |
| 0. Data exploration | Permission fields identified. 30 real threads read. Summary written | **Blocked on data.** `scripts/explore_data.py` writes the summary; reading the threads is human work |
| 1. Test set | 50 or more questions with verified answers and evidence identifiers | **Blocked on data.** Skeleton builder and validator ready |
| 2. Ingestion | Pieces correctly labelled. Payload indexes created. Re-run causes no duplicates | **Code done, verified on fixtures.** Field mapping needs correcting against the real schema |
| 3. First answers | End to end path works. Baseline recorded | **Code done, verified on fixtures.** Baseline needs the test set |
| 4. Privacy | All privacy tests pass. Filter in one place. Search cannot run unfiltered | **Code done, tests pass on fixtures.** Re-verify on real data |
| 5. Search accuracy | Context recall 0.80 or above. Each technique measured separately | **All six techniques implemented, each with its own switch in `config.yaml`.** Measurement needs the test set |
| 6. Counting | Counting accuracy 0.85 or above. All safety tests pass | **Code done, safety tests pass.** Schema description needs correcting against the real database |
| 7. Grounding | Groundedness 0.90 or above. Citations on every answer | **Code done.** Measurement needs the test set |
| 8. Model comparison | Two or more models compared identically. Decision recorded with numbers | **Tooling ready:** `eval/compare_models.py` enforces identical conditions. Needs the test set, and Fanar-1-9B still to pull |
| 9. Full data | All targets met on full data. Privacy re-verified | **Not started.** The Step 3 remedies are ready as config levers: more candidates before re-ranking, and `recency_weight` for preferring recent content |
| 10. Demonstration | Demonstration prepared. Results summary written. Limits stated | **Both halves built:** `scripts/demo.py` for the working demonstration and `eval/summarise.py` for the one page summary including the limits. Needs real data and real numbers |

## Setup gate, section 4.4

- [x] Python environment created and packages installed
- [x] Docker running, Qdrant container starts and responds
- [x] Ollama installed, and a small model responds to a test prompt
- [x] The embedding model loads and converts a test sentence, including an Arabic one
- [ ] Access to the sample data, stored inside the project data folder
- [x] Source control configured to exclude the data folder

## Phase 0 gate, section 6.3

- [ ] You can state the permission rule in terms of actual field names
- [ ] You can link a chat message to its task in code
- [ ] You have read at least 30 real chat threads yourself

The last point is not optional. Reading real conversations teaches you how people
write, what questions the data can answer, and what it cannot.

## Phase 1 gate, section 7.4

- [ ] At least 50 questions exist
- [ ] Every question has a verified correct answer
- [ ] Every search question has evidence identifiers
- [ ] At least 5 privacy tests exist with two distinct identities
- [ ] At least 8 counting questions have verified numbers
- [ ] The majority of questions are in Arabic or mixed language

`python eval/validate_testset.py` checks all six mechanically.

## Phase 2 gate, section 8.2

- [x] Every piece has all required labels, verified by inspecting a random sample of 20
- [x] Piece counts are sensible, no pieces of one word, none enormously long
- [x] Both search representations are stored
- [x] Payload indexes exist
- [x] Re-running ingestion does not duplicate content
- [x] Spot check 10 pieces by reading them, confirming each makes sense on its own

Checked against the synthetic fixtures. Repeat on real data, since the real data is
what the checks are actually about.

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
