.DEFAULT_GOAL := help
.PHONY: help setup sync lint format check check-docs check-intelligence contracts test test-unit test-go test-race test-integration test-model doctor serve health services-up services-stop migrate model engine-status daily-status
export GO111MODULE=on

UV_APP = uv run --extra intelligence --extra workbench --extra recovery
RAM_GB ?= 16
IO_WORKERS ?= 8
RUNTIME_ROOT ?= .
MODEL_DIR ?= $(RUNTIME_ROOT)/models/k2-type-0.9b

help: ## Show development commands (the default target).
	@awk 'BEGIN {FS = ":.*## "; print "Bizdar development commands:"} /^[a-zA-Z_-]+:.*## / {printf "  %-21s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@printf '\nRuntime: make serve RUNTIME_ROOT=../bizdar\nModel:   make test-model MODEL_DIR=/path/to/verified/checkpoint\n'

setup: ## Install locked Python dependencies and download Go modules; no model weights.
	uv sync --locked --extra intelligence --extra workbench --extra recovery
	go mod download

sync: setup

lint: ## Check Python formatting/lint and Go formatting/vet.
	uv run ruff check src tests tools infra/searxng
	uv run ruff format --check src tests tools infra/searxng
	test -z "$$(gofmt -l cmd contracts internal tests/helpers tools/postgres-test)"
	go vet ./...

format: ## Format Python and Go source.
	uv run ruff check --fix src tests tools infra/searxng
	uv run ruff format src tests tools infra/searxng
	gofmt -w cmd contracts internal tests/helpers tools/postgres-test

check-docs: ## Check local Markdown links, anchors, and code fences without network access.
	uv run python tools/check_docs.py

contracts: ## Validate generated schemas and shared fixtures in Python and Go.
	uv run bizdar contracts --check
	go run ./cmd/bizdar-contracts

check: lint check-docs contracts test ## Run the standard pre-commit checks.

check-intelligence: ## Run model-independent intelligence tests.
	$(UV_APP) pytest tests/unit/intelligence -q

test: test-unit test-go ## Run Python unit tests and Go tests.

test-unit: ## Run unit tests; no persistent infrastructure or model required.
	$(UV_APP) pytest tests/unit -q

test-go: ## Run Go tests.
	go test ./...

test-race: ## Run Go tests with the race detector.
	go test -race ./...

test-integration: ## Run disposable real-PostgreSQL integration tests.
	cd tools/postgres-test && go run .

test-model: ## Run the actual pinned model tests using MODEL_DIR.
	BIZDAR_MODEL_DIR="$(MODEL_DIR)" $(UV_APP) pytest tests/model -q

doctor: ## Validate configuration only; no service or upstream probes.
	uv run bizdar doctor

serve: ## Start the private workbench against RUNTIME_ROOT.
	$(UV_APP) bizdar serve --runtime-root "$(RUNTIME_ROOT)" --ram-gb "$(RAM_GB)" --workers "$(IO_WORKERS)"

health: ## Probe the existing runtime without an upstream search/inference request.
	$(UV_APP) bizdar health --local --runtime-root "$(RUNTIME_ROOT)"

services-up: ## Start the runtime's existing Docker services.
	$(UV_APP) bizdar services up --runtime-root "$(RUNTIME_ROOT)"

services-stop: ## Stop the runtime's Docker services and retain volumes.
	$(UV_APP) bizdar services stop --runtime-root "$(RUNTIME_ROOT)"

migrate: ## Apply current migrations and provision roles in RUNTIME_ROOT.
	$(UV_APP) bizdar services migrate --runtime-root "$(RUNTIME_ROOT)"

model: ## Serve the verified local MODEL_DIR checkpoint in the foreground.
	$(UV_APP) bizdar-intelligence serve --model-directory "$(MODEL_DIR)"

engine-status: ## Inspect continuous research in RUNTIME_ROOT.
	$(UV_APP) bizdar engine status --runtime-root "$(RUNTIME_ROOT)"

daily-status: engine-status
