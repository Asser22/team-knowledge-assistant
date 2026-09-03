.PHONY: help setup hooks check test test-all test-privacy test-safety lint format \
        services services-stop ingest-fixtures serve demo eval compare-models summarise validate-testset clean \
        load-data ingest-poc ingest-full check-index demo-poc web

PYTHON := .venv/bin/python
PYTEST := .venv/bin/pytest

help:
	@echo "setup            create the virtual environment, install packages, install hooks"
	@echo "hooks            install the pre-commit hook required by Appendix F.6"
	@echo "services         start Qdrant (and the Docker runtime if needed)"
	@echo "services-stop    stop Qdrant"
	@echo "check            verify the environment gate from section 4.4"
	@echo "test             unit, privacy, and safety tests, no models needed"
	@echo "test-all         everything, including integration tests"
	@echo "test-privacy     privacy tests only, blocking"
	@echo "test-safety      counting path safety tests only, blocking"
	@echo "lint             ruff check"
	@echo "format           ruff format"
	@echo "ingest-fixtures  load the synthetic fixtures into Qdrant"
	@echo ""
	@echo "  the real data:"
	@echo "load-data        convert the SQL Server dump into data/taskedin.db"
	@echo "ingest-poc       index the 400 group demonstration slice (about 2 minutes)"
	@echo "ingest-full      index everything, with progress (about 6 hours)"
	@echo "check-index      check the Phase 2 gate against what is actually indexed"
	@echo "demo-poc         the demonstration on real data; ANSWERS=1 to generate answers"
	@echo ""
	@echo "serve            run the API on port 8000"
	@echo "demo             end to end demonstration against the fixtures"
	@echo "eval             run the evaluation, needs LABEL=\"what changed\""
	@echo "compare-models   Phase 8: compare models, needs MODELS=\"a b\""
	@echo "summarise        Phase 10: build the one page results summary"
	@echo "validate-testset check the test set against the Phase 1 criteria"

setup:
	python3 -m venv .venv
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -r requirements.txt
	$(MAKE) hooks

hooks:
	git config core.hooksPath .githooks
	chmod +x .githooks/pre-commit
	@echo "pre-commit hook installed: lint, privacy, safety, and unit tests run on every commit"

# Qdrant, natively if the binary is there and in Docker otherwise. Both are the same
# Qdrant on the same port, and nothing in the project can tell them apart. The native
# one is preferred on a development machine because Docker Desktop puts it inside a
# virtual machine that claims several gigabytes, which on a 16GB machine is memory the
# language model and the re-ranker need; on this mini the VM would not boot at all.
# The server will run the Docker one, which is why docker-compose.yml stays.
services:
	@if [ -x "$${QDRANT_BINARY:-$$HOME/qdrant-native/qdrant}" ]; then \
		bash scripts/qdrant.sh start; \
	else \
		docker info >/dev/null 2>&1 || colima start; \
		docker compose up -d; \
		echo "waiting for Qdrant"; \
		for i in $$(seq 1 30); do \
			curl -sf http://localhost:6333/ >/dev/null && echo "Qdrant is up" && exit 0; \
			sleep 1; \
		done; echo "Qdrant did not come up" && exit 1; \
	fi

services-stop:
	@if [ -f logs/qdrant.pid ]; then bash scripts/qdrant.sh stop; else docker compose down; fi

check:
	$(PYTHON) -m scripts.check_setup

test:
	$(PYTEST) -q -m "not integration"

test-all:
	$(PYTEST) -q

test-privacy:
	$(PYTEST) tests/test_privacy.py -v

test-safety:
	$(PYTEST) tests/test_sql_safety.py tests/test_counting.py -v

lint:
	$(PYTHON) -m ruff check src tests eval scripts

format:
	$(PYTHON) -m ruff format src tests eval scripts

# Always to its own collection, never the configured one. This passed no --collection
# for months, which was harmless only while config.yaml named a collection nothing
# built. It now names the full corpus, and --full-rebuild would have dropped 290,903
# real pieces and replaced them with twenty invented ones.
FIXTURES_COLLECTION ?= taskedin_test_fixtures

ingest-fixtures:
	$(PYTHON) -m src.ingest.run \
		--tasks-file tests/fixtures/tasks.json \
		--chat-file tests/fixtures/chat.json \
		--collection $(FIXTURES_COLLECTION) \
		--full-rebuild

serve:
	.venv/bin/uvicorn src.api.main:app --reload --port 8000

demo:
	$(PYTHON) -m scripts.demo

# The real data. DB and COLLECTION can be overridden; the defaults are what the
# documentation refers to.
DB ?= data/taskedin.db
COLLECTION ?= taskedin_poc

load-data:
	$(PYTHON) -m scripts.load_sqlserver_dump

ingest-poc:
	$(PYTHON) -m src.ingest.run --taskedin-db $(DB) \
		--limit 400 --collection $(COLLECTION) --full-rebuild

ingest-full:
	$(PYTHON) -m src.ingest.run --taskedin-db $(DB) \
		--collection taskedin_full --full-rebuild --progress

check-index:
	$(PYTHON) -m scripts.check_index --collection $(COLLECTION)

demo-poc:
	$(PYTHON) -m scripts.demo_poc --collection $(COLLECTION) $(if $(ANSWERS),--with-answers,)

eval:
	@test -n "$(LABEL)" || (echo "usage: make eval LABEL=\"what changed\"" && exit 1)
	$(PYTHON) eval/run_eval.py --label "$(LABEL)"

compare-models:
	@test -n "$(MODELS)" || (echo 'usage: make compare-models MODELS="gemma3:12b fanar-1-9b"' && exit 1)
	$(PYTHON) eval/compare_models.py --models $(MODELS)

summarise:
	@test -n "$(FINAL)" || (echo 'usage: make summarise FINAL=<file.json> [BASELINE=<file.json>]' && exit 1)
	$(PYTHON) eval/summarise.py --final "$(FINAL)" $(if $(BASELINE),--baseline "$(BASELINE)",)

validate-testset:
	$(PYTHON) eval/validate_testset.py $(if $(wildcard $(DB)),--database $(DB),)

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf .pytest_cache .ruff_cache

web:
	@echo "TaskedIn Assistant  ->  http://localhost:8000"
	@TASKEDIN_DEV_AUTH=1 TASKEDIN_DB_URL=sqlite:///data/taskedin.db \
	  uvicorn src.api.main:app --port 8000
