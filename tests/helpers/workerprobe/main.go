// workerprobe is a test bridge, not an application service or crawler.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type request struct {
	Reservation  platform.BudgetReservation `json:"reservation"`
	RequestsUsed int64                      `json:"requests_used"`
	BytesUsed    int64                      `json:"bytes_used"`
	Operation    string                     `json:"operation"`
	Job          platform.Job               `json:"job"`
	MaxAttempts  int                        `json:"max_attempts"`
	Worker       string                     `json:"worker"`
	LeaseSeconds int                        `json:"lease_seconds"`
	Types        []string                   `json:"types"`
	ID           string                     `json:"id"`
	Token        string                     `json:"token"`
	Result       string                     `json:"result"`
	Followups    []platform.Job             `json:"followups"`
	Kind         string                     `json:"kind"`
	Retryable    bool                       `json:"retryable"`
	Available    time.Time                  `json:"available_at"`
	Root         string                     `json:"root"`
	Content      []byte                     `json:"content"`
	Digest       string                     `json:"digest"`
	MaxBytes     int64                      `json:"max_bytes"`
}

func run(ctx context.Context, r request) (any, error) {
	if r.Operation == "artifact_put" || r.Operation == "artifact_read" {
		store, err := platform.NewArtifactStoreWithPolicy(r.Root, platform.StoragePolicy{})
		if err != nil {
			return nil, err
		}
		defer store.Close()
		if r.Operation == "artifact_put" {
			return store.Put(bytes.NewReader(r.Content), r.MaxBytes)
		}
		return store.Read(r.Digest, r.MaxBytes)
	}
	conn, err := pgx.Connect(ctx, os.Getenv("BIZDAR_TEST_DSN"))
	if err != nil {
		return nil, errors.New("test database connection failed")
	}
	defer conn.Close(ctx)
	if r.Operation == "budget_reserve" || r.Operation == "budget_settle" {
		ledger, err := platform.NewBudgetLedger(conn)
		if err != nil {
			return nil, err
		}
		if r.Operation == "budget_reserve" {
			return nil, ledger.Reserve(ctx, r.Reservation)
		}
		return nil, ledger.Settle(ctx, r.ID, r.RequestsUsed, r.BytesUsed)
	}
	queue, err := platform.NewQueue(conn)
	if err != nil {
		return nil, err
	}
	switch r.Operation {
	case "enqueue":
		return queue.Enqueue(ctx, r.Job, r.MaxAttempts)
	case "claim":
		return queue.Claim(ctx, r.Worker, r.LeaseSeconds, r.Types)
	case "heartbeat":
		return queue.Heartbeat(ctx, r.ID, r.Token, r.LeaseSeconds)
	case "finish":
		return nil, queue.Finish(ctx, r.ID, r.Token, r.Result, r.Followups)
	case "fail":
		return nil, queue.Fail(ctx, r.ID, r.Token, r.Kind, r.Retryable, r.Available)
	case "reap":
		return queue.ReapExpired(ctx)
	default:
		return nil, fmt.Errorf("unknown test operation %q", r.Operation)
	}
}

func main() {
	decoder := json.NewDecoder(os.Stdin)
	decoder.UseNumber()
	var r request
	if err := decoder.Decode(&r); err != nil {
		fmt.Fprintln(os.Stderr, "invalid test request")
		os.Exit(1)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	result, err := run(ctx, r)
	code := ""
	if errors.Is(err, platform.ErrStaleLease) {
		code = "stale_lease"
	}
	if errors.Is(err, platform.ErrInputConflict) {
		code = "input_conflict"
	}
	if err != nil && code == "" {
		code = "other"
	}
	// SQL errors contain no credentials; connection errors above are deliberately generic.
	message := ""
	if err != nil {
		message = err.Error()
	}
	json.NewEncoder(os.Stdout).Encode(map[string]any{"result": result, "error_code": code, "error": message})
}
