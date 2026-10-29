package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func captureSearchInput(ctx context.Context, path, budget string, store *platform.ArtifactStore, out io.Writer) error {
	var input fetch.SearchInput
	body, err := readJSON(path, &input, 1<<20)
	if err != nil {
		return err
	}
	if err = input.Validate(); err != nil {
		return err
	}
	snapshot, err := store.Put(bytes.NewReader(body), 1<<20)
	if err != nil {
		return err
	}
	conn, err := catalogConnection(ctx)
	if err != nil {
		return err
	}
	defer conn.Close(context.Background())
	ledger, err := platform.NewBudgetLedger(conn)
	if err != nil {
		return err
	}
	state := os.Getenv("BIZDAR_EGRESS_STATE_DIR")
	if state == "" {
		state = "data/acquisition/egress"
	}
	admission, err := fetch.NewSharedAdmission(state, 8, 2*time.Second)
	if err != nil {
		return err
	}
	defer admission.Close()
	result, err := fetch.SearchLocal(ctx, input, budget, ledger, store, admission)
	if err != nil {
		failure := map[string]any{"version": "local-business-search-run-v1", "status": "failed", "error_kind": "search_unavailable", "input_ref": snapshot.Ref()}
		if result.ReservationID != "" {
			failure["reservation_id"] = result.ReservationID
		}
		if result.Artifact.SHA256 != "" {
			failure["artifact"] = result.Artifact
		}
		var delayed *fetch.AdmissionDelay
		if errors.As(err, &delayed) {
			failure["status"], failure["error_kind"], failure["available_at"] = "deferred", "shared_egress_cooldown", delayed.Until
		}
		if outputErr := encodeCycleOutput(out, failure); outputErr != nil {
			return outputErr
		}
		return err
	}
	result.InputRef = snapshot.Ref()
	return encodeCycleOutput(out, result)
}
