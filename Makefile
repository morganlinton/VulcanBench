# VulcanBench Makefile - primary developer interface
SHELL := /bin/bash
# The first interpreter new enough for requires-python (macOS ships python3 3.9).
# Override with: make setup PYTHON=/path/to/python3.12
PYTHON ?= $(shell for p in python3.12 python3.13 python3.14 python3; do command -v $$p && break; done)
VENV := .venv
VENV_BIN := $(VENV)/bin
PIP := $(VENV_BIN)/pip
PYTEST := $(VENV_BIN)/pytest
PYTEST_GATE := --strict-markers --cov=harness --cov-report=term-missing:skip-covered --cov-fail-under=80
RUFF := $(VENV_BIN)/ruff
MYPY := $(VENV_BIN)/mypy
VULCANBENCH := $(VENV_BIN)/vulcanbench

# Put the venv's bin on PATH for every recipe, so tools the tests shell out to
# (python -m pytest, ruff, bandit, radon, go, node) resolve without activating
# the venv. This makes `make ci` behave the same from any shell.
export PATH := $(abspath $(VENV_BIN)):$(PATH)

.PHONY: help setup clean install dev test lint no-emdash typecheck fmt ci check-suites freeze-suite bench-tag run-worktree gui gui-backend gui-dashboard app docker-up docker-down validate-tasks sandbox-image sandbox-image-rust sandbox-image-rust-2024 sandbox-image-node-ts sandbox-image-node-dompurify sandbox-image-go-1.26 sandbox-image-computer-use sandbox-image-computer-use-macos sandbox-image-all agent-image-codex agent-image-claude-code
.DEFAULT_GOAL := help

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

setup: $(VENV)/touch ## One-command setup: create venv, install editable + dev deps (run once after clone)
	@echo "✅ VulcanBench dev environment ready. Activate with: source $(VENV)/bin/activate"
	@echo "   Then: vulcanbench --help"
	@echo "   Dashboard: cd dashboard && npm install && npm run dev"

$(VENV)/touch: pyproject.toml
	@$(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { \
		echo "VulcanBench needs Python 3.12 or newer; $(PYTHON) is $$($(PYTHON) -V 2>&1)."; \
		echo "Install one (macOS: brew install python@3.12) or run: make setup PYTHON=/path/to/python3.12"; exit 1; }
	$(PYTHON) -m venv $(VENV)
	$(PIP) install --upgrade pip setuptools wheel
	$(PIP) install -e ".[dev,test]"
	@touch $(VENV)/touch

clean: ## Remove venv, build artifacts, runs (keep source)
	rm -rf $(VENV) .ruff_cache .mypy_cache .pytest_cache __pycache__ dist build *.egg-info runs/* || true
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

install: setup ## Alias for setup

dev: setup ## Install in editable mode (already done in setup)

test: setup ## Run fast unit tests (target >=80% coverage on harness)
	$(PYTEST) -m "not slow and not docker" $(PYTEST_GATE)

test-all: setup ## Run all tests including slow/Docker (CI)
	$(PYTEST) $(PYTEST_GATE)

lint: setup ## Ruff lint + format check (zero warnings enforced) + no em-dashes in prose
	$(RUFF) check .
	$(RUFF) format --check .
	$(VENV_BIN)/python scripts/check_no_emdash.py

no-emdash: setup ## Fail if any project-authored prose file contains an em-dash (U+2014)
	$(VENV_BIN)/python scripts/check_no_emdash.py

fmt: setup ## Auto-format with ruff
	$(RUFF) format .
	$(RUFF) check --fix .

typecheck: setup ## Strict mypy
	$(MYPY) harness backend alembic/env.py scripts/ingest_runs.py

ci: lint typecheck check-suites test ## Full local CI (lint + types + frozen suites + fast tests)

check-suites: setup ## Fail if any frozen suite drifted from its tasks/<suite>/suite.lock.json
	$(VENV_BIN)/python -m harness.suite_lock check

freeze-suite: setup ## Freeze or re-freeze a suite after a version bump: make freeze-suite SUITE=<dir>
	@test -n "$(SUITE)" || (echo "usage: make freeze-suite SUITE=<suite dir under tasks/>" && exit 2)
	$(VENV_BIN)/python -m harness.suite_lock freeze $(SUITE)

bench-tag: ## Tag clean, pushed main for a sweep: make bench-tag LABEL=<label> [PUSH=1]
	@test -n "$(LABEL)" || (echo "usage: make bench-tag LABEL=<label> [PUSH=1]" && exit 2)
	bash scripts/cut_bench_tag.sh $(LABEL) $(if $(PUSH),--push,)

run-worktree: ## Pinned checkout + own venv for running sweeps: make run-worktree TAG=bench/...
	@test -n "$(TAG)" || (echo "usage: make run-worktree TAG=<bench tag>" && exit 2)
	bash scripts/run_worktree.sh $(TAG)

sandbox-image: ## Build the Docker sandbox base image (Python, Go, Node)
	docker build -t vulcanbench/sandbox:base -f sandbox/Dockerfile.base .
	@echo "✅ Built vulcanbench/sandbox:base, default for most tasks"

sandbox-image-rust: sandbox-image ## Build Rust sandbox image (extends base)
	docker build -t vulcanbench/sandbox:rust -f sandbox/Dockerfile.rust .
	@echo "✅ Built vulcanbench/sandbox:rust, auto-selected for Rust tasks"

sandbox-image-rust-2024: sandbox-image ## Build Rust sandbox image on a newer toolchain (edition 2024 crates)
	docker build -t vulcanbench/sandbox:rust-2024 -f sandbox/Dockerfile.rust-2024 .
	@echo "✅ Built vulcanbench/sandbox:rust-2024, for crates whose MSRV exceeds :rust"

sandbox-image-node-ts: sandbox-image ## Build Node/TypeScript sandbox image (extends base)
	docker build -t vulcanbench/sandbox:node-ts -f sandbox/Dockerfile.node-ts .
	@echo "✅ Built vulcanbench/sandbox:node-ts, auto-selected for JS/TS tasks"

sandbox-image-node-dompurify: sandbox-image-node-ts ## Build the node-ts + jsdom image VulcanCyber's DOMPurify task needs
	docker build -t vulcanbench/sandbox:node-dompurify -f sandbox/Dockerfile.node-dompurify .


sandbox-image-go-1.26: sandbox-image ## Build Go 1.26 sandbox image (for repos whose go.mod needs go >= 1.24)
	docker build -t vulcanbench/sandbox:go-1.26 -f sandbox/Dockerfile.go-1.26 .
	@echo "✅ Built vulcanbench/sandbox:go-1.26, for Go modules newer than the base image's 1.23"

sandbox-image-computer-use: ## Build the computer-use sandbox image (Xvfb, Chromium, xdotool; tasks/computer-use-v1)
	docker build -t vulcanbench/sandbox:cu-base -f sandbox/Dockerfile.computer-use $(if $(filter arm64 aarch64,$(shell uname -m)),--build-arg PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:739ba32ae445e8d58f3d90feb85f83bebc8346f8dd280fa1eb5848f4ff1ed163,) sandbox/computer-use

sandbox-image-computer-use-macos: ## Build the macOS computer-use agent image (MCP tools over VNC; tasks/computer-use-macos-v1)
	docker build -t vulcanbench/sandbox:cu-mac -f sandbox/Dockerfile.computer-use-macos $(if $(filter arm64 aarch64,$(shell uname -m)),--build-arg PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:739ba32ae445e8d58f3d90feb85f83bebc8346f8dd280fa1eb5848f4ff1ed163,) sandbox/computer-use

sandbox-image-all: sandbox-image sandbox-image-rust sandbox-image-rust-2024 sandbox-image-node-ts sandbox-image-node-dompurify sandbox-image-go-1.26 ## Build base + Rust + Node/TS + DOMPurify + Go-1.26 sandbox images

agent-image-codex: ## Build the containerized-agent image for codex on BASE (default sandbox:base)
	$(VENV_BIN)/python -m harness.agent.agent_images --harness codex --base $(or $(BASE),vulcanbench/sandbox:base)

agent-image-claude-code: ## Build the containerized-agent image for claude-code on BASE (default sandbox:base)
	$(VENV_BIN)/python -m harness.agent.agent_images --harness claude-code --base $(or $(BASE),vulcanbench/sandbox:base)

docker-up: ## Start local Postgres (see docker-compose.prod.yml for full stack)
	docker compose up -d db

docker-down: ## Stop local stack
	docker compose down -v

vulcanbench-version: setup ## Smoke: verify CLI entrypoint
	$(VULCANBENCH) --version

dashboard-dev: ## Start Next.js dashboard (assumes npm install done)
	cd dashboard && npm run dev

# Local run GUI (docs/GUI.md). Loopback only; the runner routes refuse other clients.
gui-backend: setup ## Run GUI backend with the runner enabled on 127.0.0.1:8000
	bash scripts/gui_backend.sh 8000

gui-dashboard: ## Run GUI dashboard bound to 127.0.0.1:3000 (needs npm install in dashboard/)
	cd dashboard && npm run dev -- --hostname 127.0.0.1 --port 3000

gui: ## Run GUI: backend and dashboard together (Ctrl-C stops both)
	@$(MAKE) -j2 gui-backend gui-dashboard

app: setup ## Build the Mac app for this checkout: desktop/dist/mac-arm64/VulcanBench.app (needs node 22)
	cd desktop && npm ci --no-audit --no-fund && npm run dist
	@echo "open desktop/dist/mac-arm64/VulcanBench.app"

validate-tasks: setup ## Validate all task definitions (gold-solves, fail-to-pass, determinism)
	$(VENV_BIN)/python scripts/validate_tasks.py tasks/v1

validate-tasks-docker: sandbox-image-all ## Validate all tasks inside Docker (matches benchmark runs)
	$(VENV_BIN)/python scripts/validate_tasks.py tasks/v1 --sandbox docker

validate-cyber: sandbox-image-all ## Validate the VulcanCyber v1 suite inside Docker (gold-solves, fail-to-pass, determinism)
	$(VENV_BIN)/python scripts/validate_tasks.py tasks/vulcancyber-v1 --sandbox docker
