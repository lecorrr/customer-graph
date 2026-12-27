.DEFAULT_GOAL := help
.PHONY: help install format check test test-db test-db-down demo demo-down stress measure ask check-bi check-infra fabric-wheel clean

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and pytest
# plugins ahead of the virtual environment's.
unexport PYTHONPATH

TEST_DB := customer-graph-test-db
# Where the tests find the graph database. Make looks when a recipe starts, so that `make test-db check`
# sees the one it has just started. Without any, the tests of the graph are skipped on a laptop. In the
# pipeline they would fail.
GRAPH = $(if $(shell docker ps --quiet --filter name=^$(TEST_DB)$$ 2>/dev/null),TEST_FALKORDB_URL=$${TEST_FALKORDB_URL:-redis://:write@127.0.0.1:16380})

USD ?= 1
HALF ?= development

help: ## this list
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "%-14s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

install: ## install everything from uv.lock (needs uv, Java 17 or 21, tesseract and poppler)
	uv sync --locked

format: ## format, and fix what the linter can fix
	uv run ruff format .
	uv run ruff check --fix .

check: ## everything the pipeline runs on the code: format, lint, import rules, types, tests, coverage
	uv run ruff format --check .
	uv run ruff check .
	uv run lint-imports
	uv run mypy
	$(GRAPH) uv run coverage run -m pytest
	uv run coverage combine --quiet
	uv run coverage report

test: ## the tests that need no Spark: about half a minute
	$(GRAPH) uv run pytest tests simulators/tests --ignore tests/lakehouse

test-db: ## start an empty graph database for the tests, from the project's own image
	docker build --quiet --tag customer-graph-db docker/graph
	docker run --detach --rm --name $(TEST_DB) --publish 127.0.0.1:16380:6379 --read-only --cap-drop ALL \
	  --tmpfs /tmp:mode=1777 --tmpfs /var/lib/falkordb/data:uid=10002 \
	  --env GRAPH_PASSWORD=write --env GRAPH_READER_PASSWORD=read customer-graph-db

test-db-down: ## stop it
	docker stop $(TEST_DB)

demo: ## the whole system with the invented company: http://localhost:8000 (needs only Docker)
	docker compose up --build --detach --wait --wait-timeout 900
	@echo
	@echo "Open http://localhost:8000 and sign in as somebody. Different people see different things:"
	@echo "  rupert.nakata@larkmoor.example    Chief Revenue Officer: contracts, prices, forecasts, risks"
	@echo "  imogen.sandoval@larkmoor.example  Support Engineer: cases and defects, no contract, no price"
	@echo "Questions in plain language need a language model: put a key into .env, as the README says."

demo-down: ## stop the demo and delete its data
	docker compose down --volumes

stress: ## how many people can use the demo at the same time? Five to seven minutes (needs the demo and Linux)
	python3 scripts/stress.py

measure: ## the measures that cost nothing: scans, reading with rules, search (needs the demo)
	uv run python -m evals scans
	uv run python -m evals read
	uv run python -m evals fair
	uv run python -m evals rehearse
	uv run python -m evals search

ask: ## ask the assistant the evaluation's questions. Costs money: USD=5 HALF=held-out
	uv run python -m evals rehearse
	uv run python -m evals ask --usd $(USD) --half $(HALF)

# SCHEMAS is a clone of github.com/microsoft/json-schemas; .github/workflows/ci.yml shows a small one.
check-bi: ## load the Power BI model with Microsoft's library, check the report (.NET 10, SCHEMAS=folder)
	dotnet run --project tools/check-model -- fabric/Customers.SemanticModel
	uv run python scripts/check_report.py $(SCHEMAS)

check-infra: ## compile the Azure templates, warnings count (needs the Bicep CLI)
	bicep build infra/main.bicep --stdout > /dev/null
	bicep build-params infra/main.bicepparam --stdout > /dev/null
	bicep lint infra/main.bicep

fabric-wheel: ## build the package that the Fabric environment installs
	uv build --package customer-lakehouse --wheel --no-create-gitignore \
	  --out-dir fabric/customer_lakehouse.Environment/Libraries/CustomLibraries

clean: ## remove everything this project put on this machine: containers, images, data, .venv
	-command -v docker > /dev/null && docker rm --force $(TEST_DB) 2> /dev/null
	-command -v docker > /dev/null && docker compose down --volumes --remove-orphans --rmi all
	rm -rf .venv var evals/runs fabric/customer_lakehouse.Environment/Libraries/CustomLibraries
	rm -rf tools/check-model/bin tools/check-model/obj infra/build spark-warehouse metastore_db derby.log
	rm -rf .mypy_cache .ruff_cache .pytest_cache .hypothesis .import_linter_cache .coverage .coverage.*
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	@echo "Left alone, because other projects may use them: uv's cache ('uv cache clean' empties it)"
	@echo "and Docker's build cache ('docker builder prune')."
