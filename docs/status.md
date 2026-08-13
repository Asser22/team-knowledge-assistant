# Status, before the data arrives

Written 12 August 2026. Everything below was built and tested without any real
company data. Read the "What is assumed" section before trusting anything here.

## What is ready

The whole pipeline is written and runs end to end against synthetic fixtures.

| Area | State |
| --- | --- |
| Environment | Python 3.13, Qdrant 1.19 in Docker, Ollama with Gemma-3-12B, BGE-M3 and BGE-reranker-v2-m3 downloaded and verified |
| Ingestion | Format detection (JSON, JSONL, CSV, TSV, Excel, Firebase map), column mapping, cleaning, splitting, labelling, context descriptions, embedding, indexing, incremental re-runs |
| Search | Hybrid dense and sparse retrieval with RRF fusion, re-ranking, question rewriting, date filtering, surrounding conversation |
| Privacy | Filter defined in one place, required argument on every search, applied to every SQL query, tested |
| Counting | SQL generation, seven safety controls, permission scoping, execution, criteria reported with the number |
| Answering | Citations, four coverage cases, groundedness verification pass |
| API | `/ask`, `/health`, `/admin/ingest`, identity from session only. Booted with uvicorn and exercised over real HTTP, not only through the test client |
| Evaluation | Metrics, local judge, run recorder, run comparison, test set validator, judge agreement check |
| Tooling | Setup gate check, model downloader, Phase 0 explorer, test set skeleton builder, demonstration script, Phase 8 model comparison, Phase 10 summary generator |
| Tests | 247 passing without services, 32 more against real Qdrant and the real models |
| Continuous checking | Pre-commit hook and a CI workflow; privacy and safety failures block the commit, as does staging anything under `data/` |

Each of the six Phase 5 techniques has its own switch in `config.yaml`, so each can
be turned off and measured on its own, which is what Phase 5 requires.

## What is proven, and what is only assumed

**Proven on synthetic fixtures, with the real models.** The privacy filter isolates
two identities completely, in both the search path and the counting path, verified
against real BGE-M3 embeddings in Qdrant rather than mocks. Counting queries are
scoped so a total never includes another person's records. Write statements,
multi-statement injections, comment-hidden writes, queries against tables outside
the allow list, and queries referencing the tasks table more than once are all
rejected. Re-running ingestion does not duplicate content. Arabic and
mixed-language text survives cleaning and splitting intact. Date filtering narrows
to the right period, and parent expansion adds surrounding conversation without
widening access.

`python -m scripts.demo` shows this: the same question about a delayed delivery
returns the investigation to the person who owns it, and nothing of it at all to
someone without access.

**Assumed, and to be corrected in Phase 0.** Every field name. The internal format
in `src/models.py` follows Appendix A of the design document, but the real export
will differ. Three places need correcting against the real data, and they are the
first work when it arrives:

1. The field names. For a file export this is the `--field-map`, which
   `scripts/explore_data.py` drafts for you — no code change. For the database and
   Firebase sources it is `src/ingest/extract.py`, where `TaskDatabaseSource` and
   `FirebaseChatSource` deliberately raise `NotImplementedError` rather than guessing.
2. `src/sql/schema_description.py` — the database description given to the model.
   This has more effect on counting accuracy than any other single choice.
3. `src/permissions/filter.py` — the filter uses `creator_id` and `assignee_ids`.
   If the real data stores assignees in a separate table, or as a single value,
   this changes. It is the single most important detail in the project.

**Not measured at all.** Context recall, groundedness, answer correctness, and
counting accuracy are all zero-information right now: the metrics are implemented
but there is no test set to run them against, and a test set cannot be written
without real content to write questions about.

## Deviations from the plan, and why

Three, all deliberate and all reversible.

**The re-ranker loads through sentence-transformers, not FlagEmbedding.**
Section 4.2 allows either. FlagEmbedding's `FlagReranker` calls a tokeniser method
that transformers 5 removed, so it fails to load. `sentence_transformers.CrossEncoder`
loads the same BAAI/bge-reranker-v2-m3 weights and ranks correctly. BGE-M3 itself
still uses FlagEmbedding, because it is what produces the dense and sparse
representations together.

**ragas is not installed.** Section 4.2 lists it for accuracy measurement. Its
current release cannot be imported alongside the installed langchain-community, and
it defaults to sending content to OpenAI for judging, which ground rule 5 forbids.
`eval/metrics.py` and `eval/judge.py` implement the metrics from section 17 against
a locally running judge, which is what Phase 3 Step 4 asks for anyway. If ragas
becomes usable it slots in behind `eval/judge.py`.

**Attachment handling is written but not wired in.** Section 20 asks whether
spreadsheet contents need answering from. The splitter exists and is tested, so the
answer to that question is a config change rather than new work, but nothing calls
it yet.

## Known limits of what was built

- Conversation history is in memory, so it is lost on restart. Adequate for the
  proof of concept, which measures correctness rather than durability.
- The coverage classification reads the answer text for phrases like "does not
  contain". It works because the prompt requires the model to state its gaps, but it
  is a heuristic. It has already been wrong once: the marker list was written from
  guessed phrasings and missed "does not provide a direct answer", the phrasing the
  model actually used, so an answer that found nothing was labelled `full`. The
  markers now come from real output, but keep checking them against the answers you
  read in Phase 7, and add any new phrasing to `detect_coverage` with a test.
- The router decides unambiguous counting questions in code and asks the model for
  the rest. Search is the fallback when the model is unavailable, because a
  misroute to search gives a less direct answer rather than a wrong number.
- `estimate_tokens` is word based, not a real tokeniser. Chunk sizes are therefore
  approximate. Phase 5 improvement 6 revisits splitting with measurement anyway.
- This machine has 8 GB of RAM. The models load and run, but slowly, and loading
  the language model and the embedding model together causes swapping. Correctness
  work is fine here; the final measurement belongs on the server in section 16.

## First steps when the data arrives

In order. Do not skip ahead; several of these exist to catch problems early.

1. Put the data in `data/`. Confirm `git check-ignore -q data/x.json` passes.
2. `python -m scripts.check_setup` — the data folder check should now pass too.
3. `python -m scripts.explore_data --tasks data/... --chat data/...`
   Writes `docs/phase0-data-summary.md`. Read it fully.
4. Correct the field names. For a file export this is the `--field-map` from step 3,
   no code change needed. For the database and Firebase sources it is
   `src/ingest/extract.py`. Either way, also correct
   `src/sql/schema_description.py` and check the assumption in
   `src/permissions/filter.py` still holds.
5. Read at least 30 real chat threads yourself. This is required by section 6.3 and
   is not something the tooling can do for you.
6. `python -m scripts.build_testset_skeleton --tasks data/... --chat data/...`
   then fill in every TODO with real questions and verified answers.
7. `python eval/validate_testset.py` until it passes.
8. ```bash
   python -m src.ingest.run \
     --tasks-file data/<tasks export> --chat-file data/<chat export> \
     --field-map data/field-map.json --chat-field-map data/chat-field-map.json \
     --limit 300 --full-rebuild
   ```

   The export format does not need converting first: JSON, JSON Lines, CSV, TSV, and
   Excel are all read directly, as is a Firebase style object keyed by id. A `.sql`
   dump is the one case that must be loaded into a database first, and the error says
   how. The field map renames the export's columns to the internal names, and step 3
   drafts it for you.

   **Use `--full-rebuild` on the first real ingestion.** Without it, anything already
   in the collection stays there. The Qdrant collections were left empty on handover
   for exactly this reason, but `make demo` and the integration tests both write
   synthetic fixtures into Qdrant, and synthetic content sitting in the same index as
   real content would be retrieved and cited as though it were real. The demo and the
   tests use their own collection names, so the risk is only in re-using
   `taskedin_content` after loading fixtures into it.
9. `pytest -q` — the privacy tests must pass on real data before anything else.
10. `python eval/run_eval.py --label "baseline"` and record it in
    `docs/results-log.md`. Expect context recall around 0.5 to 0.65 and correctness
    around 0.5 at this point; Phase 5 is where those improve.

## State the project was left in

- Working tree clean, four commits, nothing tracked under `data/` except the
  placeholder that keeps the folder present after a clone.
- Qdrant is running but holds **no collections**. They were deleted deliberately so
  no synthetic fixture content can be mistaken for, or mixed with, real data. Run
  `make ingest-fixtures` or `make demo` to recreate them for a demonstration.
- `data/` holds only `.gitkeep`. The request logs and the ingestion state file from
  local testing were removed, so the first real log line is the first real request.
- Models present locally: `gemma3:12b` (the real choice), `gemma3:1b` (used only for
  fast HTTP smoke tests), BGE-M3 and BGE-reranker-v2-m3.

## Where things live

`docs/operations.md` lists the security and operational controls still needed before
real employees use this, several of which are deliberately absent at this stage.
`docs/how-it-works.md` explains how the system works, and is the place to start if
you have not read the code. `docs/phase-checklist.md` tracks every phase gate. `docs/results-log.md` is the
record required by ground rule 3. `docs/commands.md` lists every command, and
`docs/troubleshooting.md` maps each symptom in section 18 of the plan to the file or
switch that applies here.
