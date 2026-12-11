# Written for Git Bash on Windows and bash on Linux (CI). POSIX commands only.
SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV ?= uv
# Git Bash rewrites /container/paths given to docker.exe into Windows paths: turn that off.
export MSYS_NO_PATHCONV := 1
# Compose reads .env for ${VAR} values; ENV_FILE=other.env points it at another file.
ENV_FILE ?= .env
# Exported so docker-compose.yml passes the same file to the agent container (env_file).
export ENV_FILE
COMPOSE ?= docker compose --env-file $(ENV_FILE)

.PHONY: help sync lint format test up down ingest eval-smoke eval eval-record \
	eval-readme eval-compare n8n-export n8n-import seed-demo-conversations demo openapi \
	purge traces-export coverage check-openapi check-n8n deps secrets-scan cost-report

# Prints a clear message for targets that a later milestone implements.
define not_implemented
	@echo "make $@: not implemented yet (milestone $(1), see docs/spec.md section 12)." >&2
	@exit 1
endef

help: ## List available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  %-26s %s\n", $$1, $$2}'

sync: ## Install the workspace and dev tools from uv.lock
	$(UV) sync --locked

lint: ## Run ruff (lint and format check) and mypy
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy

format: ## Apply ruff fixes and formatting
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

test: ## Run the test suite
	$(UV) run pytest

# Spec 12 (T8.1) and 13: at least 80 % coverage of the business logic (bookings and agent.core).
coverage: ## Run the test suite with coverage of bookings and agent.core (fails under 80 %)
	$(UV) run pytest --cov=bookings --cov=agent.core --cov-report=term --cov-fail-under=80

check-openapi: ## Fail if docs/openapi_bookings.json is not what make openapi writes
	$(UV) run python -m bookings.openapi_export
	git diff --exit-code -- docs/openapi_bookings.json

check-n8n: ## Validate n8n/workflows and n8n/credentials (JSON, nodes, no secrets)
	$(UV) run pytest -q tests/test_n8n_workflows.py

deps: ## Write docs/dependencies.md (pinned versions of packages, images and actions)
	$(UV) run python scripts/list_dependencies.py

# T8.4: secrets in the Git history (commits only: never the working tree, so never .env).
GITLEAKS_IMAGE := ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
# Docker on Windows needs C:/... rather than the /c/... of Git Bash.
REPO_DIR := $(shell pwd -W 2>/dev/null || pwd)

secrets-scan: ## Search the whole Git history for secrets with gitleaks (Docker; findings redacted)
	docker run --rm -v "$(REPO_DIR):/repo:ro" $(GITLEAKS_IMAGE) git /repo --redact --no-banner

openapi: ## Export the bookings API OpenAPI to docs/openapi_bookings.json
	$(UV) run python -m bookings.openapi_export

up: ## Build and start the Docker Compose stack and wait until it is healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop the Docker Compose stack (volumes are kept)
	$(COMPOSE) down

ingest: ## Rebuild the vector index from data/corpus (EMBEDDING_PROVIDER, CHROMA_PATH)
	$(UV) run python -m agent.rag.ingest --rebuild

# Optional filters of the evaluation: TAGS=smoke, PROMPT_VERSION=v2.
EVAL_ARGS = $(if $(TAGS),--tags $(TAGS)) $(if $(PROMPT_VERSION),--prompt-version $(PROMPT_VERSION))

# Gate of eval-smoke: the committed v1 cassettes (gpt-6-luna) score 6 of 10 and 4 of 4 tool calls
# (Q-036, Q-039).
eval-smoke: ## Replay the 10 smoke cases from eval/cassettes (no AWS, no cost); fails on regressions
	$(UV) run python -m eval.run --tags smoke --replay --no-judge --min-correctness 0.6 --min-tool-accuracy 1.0

eval: ## Run the 50 cases against the live provider of ENV_FILE (costs money; TAGS, PROMPT_VERSION)
	$(UV) run $(ENV_FILE_ARG) python -m eval.run $(EVAL_ARGS)

eval-record: ## Record cassettes and embeddings against the live provider (costs money; TAGS)
	$(UV) run $(ENV_FILE_ARG) python -m eval.run --record $(EVAL_ARGS)

eval-readme: ## Put the newest full run (RUN=eval/results/<dir> for another) in README.md
	$(UV) run python -m eval.report readme $(if $(RUN),--run $(RUN))

eval-compare: ## Compare the newest full runs of two prompt versions: make eval-compare A=v1 B=v2
	@test -n "$(A)" -a -n "$(B)" || { echo "usage: make eval-compare A=v1 B=v2" >&2; exit 2; }
	$(UV) run python -m eval.report compare $(A) $(B)

cost-report: ## Write docs/cost_and_latency.md and the README cost table from the newest full run
	$(UV) run python -m eval.cost

N8N_EXPORT_DIR := /home/node/export/workflows

n8n-export: ## Export the workflows edited in n8n to n8n/workflows (normalized, no secrets)
	$(COMPOSE) exec -T n8n sh -c 'rm -rf $(N8N_EXPORT_DIR) && n8n export:workflow --backup --output=$(N8N_EXPORT_DIR)/'
	rm -rf .n8n-export && mkdir -p .n8n-export
	$(COMPOSE) cp n8n:$(N8N_EXPORT_DIR)/. .n8n-export/
	$(UV) run python scripts/n8n_export.py .n8n-export n8n/workflows
	rm -rf .n8n-export

n8n-import: ## Import and publish n8n/workflows again (stops n8n while n8n-init runs)
	$(COMPOSE) stop n8n
	$(COMPOSE) run --rm n8n-init
	$(COMPOSE) up -d --wait n8n

seed-demo-conversations: ## Seed yesterday's demo conversations in agent.db (DATE=YYYY-MM-DD for another day)
	$(UV) run python scripts/seed_demo_conversations.py $(if $(DATE),--date $(DATE))

# Loads ENV_FILE when it exists (AGENT_DB_PATH, RETENTION_DAYS, TRACES_DIR); never required.
ENV_FILE_ARG = $(if $(wildcard $(ENV_FILE)),--env-file $(ENV_FILE))

purge: ## Delete conversations and handoffs older than RETENTION_DAYS (30); DRY_RUN=1 only counts
	$(UV) run $(ENV_FILE_ARG) python -m agent.storage.retention $(if $(DAYS),--days $(DAYS)) $(if $(DRY_RUN),--dry-run)

traces-export: ## Export the traces of conversation ID to traces/<ID>.jsonl
	@test -n "$(ID)" || { echo "usage: make traces-export ID=c_..." >&2; exit 2; }
	$(UV) run $(ENV_FILE_ARG) python -m agent.observability.traces $(ID)

AGENT_PORT ?= 8000

demo: up ## Build and start the whole stack from scratch; the demo page is at http://localhost:$(AGENT_PORT)/
	@echo "Demo page: http://localhost:$(AGENT_PORT)/  n8n: http://localhost:5678/  Mailpit: http://localhost:8025/"
	@echo "make down stops the stack (data stays in the Docker volumes)."
