.PHONY: sync check contracts test test-integration doctor
export GO111MODULE=on

sync:
	uv sync --locked
	go mod download

contracts:
	uv run bizdar contracts --check
	go run ./cmd/bizdar-contracts

test:
	uv run pytest -m "not integration" -q
	go test ./...

check:
	uv run ruff check python tests
	uv run ruff format --check python tests
	uv run bizdar contracts --check
	go vet ./...
	go test ./...
	uv run pytest -m "not integration" -q

test-integration:
	cd tools/postgres-test && go run .

doctor:
	uv run bizdar doctor
