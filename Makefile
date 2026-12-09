# Everything runs in Docker (see compose.yaml), so the host needs only Docker.

COMPOSE := docker compose
RUN := $(COMPOSE) run --rm dev scripts/in-container

.DEFAULT_GOAL := help
.PHONY: help build test test-released test-master test-master-loop bench bench-released bench-django bench-prepared bench-stages bench-spread bench-latency figures lint format shell clean

help: ## Show this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-15s %s\n", $$1, $$2}'

build: ## Build the test image (compiles django-bolt from source the first time)
	$(COMPOSE) build dev

test: test-released test-master test-master-loop ## Run every test in every environment

test-released: ## Tests against django-bolt from PyPI (Python tiers)
	$(RUN) released pytest $(ARGS)

test-master: ## Tests against django-bolt master (every tier, with the native executor)
	$(RUN) master pytest $(ARGS)

test-master-loop: ## The same, with Django-Bolt reading on its event loop (BOLT_ASYNC_ORM_ON_LOOP)
	$(COMPOSE) run --rm -e QUICKSET_TEST_ON_LOOP=1 dev scripts/in-container master pytest $(ARGS)

bench: ## Run the benchmark (about 12 minutes) and draw the figures
	scripts/bench master $(ARGS)
	$(MAKE) figures

bench-released: ## The benchmark on django-bolt from PyPI: plain Django-Bolt and the plan tier (about 5 minutes)
	scripts/bench released --output released $(ARGS)

bench-django: ## Django alone, on gunicorn and uvicorn, next to django-bolt from PyPI (about 10 minutes)
	scripts/bench released --output django --variants django-sync,django-threads,django-async,bolt $(ARGS)

bench-prepared: ## Prepared statements in PostgreSQL, off and on, next to the plan tier (about 20 minutes)
	scripts/bench released --output prepared --variants django-sync,django-prepared,django-fixed,django-fixed-prepared,bolt,bolt-prepared,plan,plan-prepared $(ARGS)

bench-stages: ## Where the time of one 10-row read goes, stage by stage, with no HTTP (about 2 minutes)
	scripts/bench-script released bench/stages.py $(ARGS)

bench-spread: ## The CPU figure across five fresh server processes for each variant (about 10 minutes)
	scripts/bench-script released bench/spread.py $(ARGS)

bench-latency: ## Latency at fixed rates with oha, below what one process can answer (about 5 minutes)
	scripts/bench-script released bench/latency.py $(ARGS)

figures: ## Draw the charts and the diagrams of the README again, from the last benchmark
	$(RUN) released python bench/chart.py
	$(RUN) released python bench/diagrams.py

lint: ## Lint, check the format and the types, in Python and in Rust
	$(RUN) released sh -c "ruff check . && ruff format --check . && mypy"
	$(COMPOSE) run --rm dev sh -c "cd native && cargo fmt --check && cargo clippy --release -- -D warnings"

format: ## Format the Python and the Rust code
	$(RUN) released ruff format .
	$(COMPOSE) run --rm dev sh -c "cd native && cargo fmt"

shell: ## Open a shell in the dev container (master environment)
	$(RUN) master bash

clean: ## Remove the containers, the volumes and the image
	$(COMPOSE) down --volumes --rmi local
