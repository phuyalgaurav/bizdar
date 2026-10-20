.PHONY: sync check check-intelligence contracts test test-race test-integration test-model doctor
export GO111MODULE=on

sync:
	uv sync --locked
	go mod download

contracts:
	uv run bizdar contracts --check
	go run ./cmd/bizdar-contracts

test:
	uv run pytest -m "not integration and not model" -q
	go test ./...

check:
	uv run ruff check python tests
	uv run ruff format --check python tests
	uv run bizdar contracts --check
	test -z "$$(gofmt -l cmd contracts internal tests/helpers tools/postgres-test)"
	go vet ./...
	go test ./...
	uv run pytest -m "not integration and not model" -q

check-intelligence:
	uv run --extra intelligence ruff check python tests
	uv run --extra intelligence ruff format --check python tests
	uv run --extra intelligence pytest tests/intelligence -m "not model" -q

test-model:
	BIZDAR_MODEL_DIR=models/k2-type-0.9b uv run --extra intelligence pytest tests/intelligence/test_model_live.py -q

test-race:
	go test -race ./...

test-integration:
	cd tools/postgres-test && go run .

doctor:
	uv run bizdar doctor
