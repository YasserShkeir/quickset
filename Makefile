# Everything runs in Docker (see compose.yaml), so the host needs only Docker.

COMPOSE := docker compose
RUN := $(COMPOSE) run --rm dev scripts/in-container

.DEFAULT_GOAL := help
.PHONY: help build test test-released test-master test-master-loop bench lint format shell clean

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

bench: ## Run the benchmark and print the table
	$(RUN) master python bench/run.py $(ARGS)

lint: ## Lint, check the format and the types
	$(RUN) released sh -c "ruff check . && ruff format --check . && mypy"

format: ## Format the Python code
	$(RUN) released ruff format .

shell: ## Open a shell in the dev container (master environment)
	$(RUN) master bash

clean: ## Remove the containers, the volumes and the image
	$(COMPOSE) down --volumes --rmi local
