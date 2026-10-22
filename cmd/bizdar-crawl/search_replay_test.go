package main

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func TestSearchReplayCLIRequiresNoDatabaseOrBootstrapAndPreservesCaptureTime(t *testing.T) {
	dir := t.TempDir()
	store, err := platform.NewArtifactStoreWithPolicy(dir, platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	input := fetch.SearchInput{Version: "local-business-search-v1", Origin: "http://127.0.0.1:1", Query: "Synthetic business", Engines: []string{"brave", "duckduckgo"}}
	encoded, _ := json.Marshal(input)
	request, err := store.Put(bytes.NewReader(encoded), 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	body, err := store.Put(bytes.NewBufferString(`{"results":[{"url":"https://example.com/","title":"Original"}],"unresponsive_engines":[]}`), 2<<20)
	if err != nil {
		t.Fatal(err)
	}
	at := time.Now().UTC().Add(-time.Hour)
	saved := fetch.SearchReport{Version: "local-business-search-run-v1", Status: "captured", InputRef: request.Ref(), ReservationID: "synthetic-reservation", Artifact: body, CapturedAt: at, Candidates: []fetch.SearchCandidate{{URL: "https://example.com/", Title: "Original"}}, UnresponsiveEngines: []any{}, ConservativeRequests: 2, ConservativeBytes: 18 << 20}
	encoded, _ = json.Marshal(saved)
	path := filepath.Join(t.TempDir(), "report.json")
	if err := os.WriteFile(path, encoded, 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("BIZDAR_DATABASE_URL", "must-not-connect")
	var out bytes.Buffer
	if err := run(context.Background(), []string{"--replay-search", path, "--search-input-ref", request.Ref(), "--artifacts", dir, "--bootstrap", "does-not-exist"}, &out); err != nil {
		t.Fatal(err)
	}
	var replayed fetch.SearchReport
	if err := json.Unmarshal(out.Bytes(), &replayed); err != nil {
		t.Fatal(err)
	}
	if !replayed.CapturedAt.Equal(at) || replayed.ReservationID != saved.ReservationID {
		t.Fatal("CLI renewed retained search")
	}
}
