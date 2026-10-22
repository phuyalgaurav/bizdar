package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/catalogs"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func TestCheckpointAdvanceRetainsEventsAndProducesReplayableReport(t *testing.T) {
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	root := catalogs.Root{URL: "https://example.com/catalog.json", Family: "stac", Publisher: "Synthetic", Countries: []string{}}
	cfg := bootstrap{Version: "catalog-bootstrap-v1", Profiles: []fetch.Profile{{Origin: "https://example.com", Rule: "test", EvidenceURL: "https://example.com/terms"}}, Roots: []catalogs.Root{root}}
	bootstrapArtifact, err := putJSON(store, cfg, 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	q := frontier.New(1000)
	for _, path := range []string{"dead.json", "catalog.json"} {
		if _, err := q.Add(frontier.Entry{Root: root, URL: "https://example.com/" + path}); err != nil {
			t.Fatal(err)
		}
	}
	state := catalogCheckpoint{Version: checkpointVersion, Cycle: "synthetic-cycle", MissionID: "70000000-0000-4000-8000-000000000001", BootstrapHash: bootstrapArtifact.SHA256, ParserVersion: catalogs.ParserVersion, MaxProbes: 2, Frontier: q.Snapshot(), EventRefs: []string{}}
	body := []byte(`{"stac_version":"1.1.0","type":"Catalog","id":"root","assets":{"one":{"href":"https://files.example.com/rows.csv"}},"links":[]}`)
	artifact, err := store.Put(bytes.NewReader(body), 8<<20)
	if err != nil {
		t.Fatal(err)
	}
	client := captureFunc(func(_ context.Context, u string) (fetch.Capture, error) {
		if u == "https://example.com/dead.json" {
			return fetch.Capture{}, errors.New("synthetic outage")
		}
		return fetch.Capture{RequestedURL: u, SourceURL: u, CapturedAt: time.Now().UTC(), MIMEType: "application/json", Artifact: artifact}, nil
	})
	first, result, err := advanceCatalog(context.Background(), state, client, store)
	if err != nil || len(first.EventRefs) != 1 || result.FinalReportRef != "" {
		t.Fatalf("first checkpoint: %+v %v", result, err)
	}
	// Emulate a new process: only serialized checkpoint bytes cross this boundary.
	wire, _ := json.Marshal(first)
	var restarted catalogCheckpoint
	if err := exactJSON(wire, &restarted); err != nil {
		t.Fatal(err)
	}
	final, result, err := advanceCatalog(context.Background(), restarted, client, store)
	if err != nil || len(final.EventRefs) != 2 || result.FinalReportRef == "" {
		t.Fatalf("resumed checkpoint: %+v %v", result, err)
	}
	var report report
	if err := readRef(store, result.FinalReportRef, 32<<20, &report); err != nil {
		t.Fatal(err)
	}
	if len(report.Events) != 2 || report.Events[0].Error == "" || len(report.Events[1].Page.Candidates) != 1 {
		t.Fatalf("source failure erased healthy continuation: %+v", report)
	}
	if _, err := verifyReplay(report, bootstrapArtifact.SHA256, store); err != nil {
		t.Fatal(err)
	}
}

func TestCheckpointJobIdentityIncludesCycleAndRejectsChangedRecipe(t *testing.T) {
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	root := catalogs.Root{URL: "https://example.com/catalog.json", Family: "stac", Publisher: "Synthetic", Countries: []string{}}
	q := frontier.New(1000)
	q.Add(frontier.Entry{Root: root, URL: root.URL})
	recipe, err := catalogRecipe(store)
	if err != nil {
		t.Fatal(err)
	}
	state := catalogCheckpoint{Version: checkpointVersion, Cycle: "day-one", MissionID: "70000000-0000-4000-8000-000000000001", BudgetID: "70000000-0000-4000-8000-000000000002", ParserVersion: catalogs.ParserVersion, RecipeHash: recipe.SHA256, MaxProbes: 2, Frontier: q.Snapshot(), EventRefs: []string{}, HostSchedule: map[string]time.Time{}}
	one, err := checkpointJob(store, state)
	if err != nil {
		t.Fatal(err)
	}
	two, err := checkpointJob(store, state)
	if err != nil {
		t.Fatal(err)
	}
	if one.InputFingerprint != two.InputFingerprint || one.PayloadRef != two.PayloadRef || one.JobID == two.JobID {
		t.Fatal("checkpoint identity depends on random job ID/time")
	}
	claim := &platform.ClaimedJob{Job: one}
	if _, err := validateCheckpoint(state, claim, recipe.SHA256); err != nil {
		t.Fatal(err)
	}
	if _, err := validateCheckpoint(state, claim, "changed"); err == nil {
		t.Fatal("changed processor accepted")
	}
	state.Cycle = "day-two"
	three, err := checkpointJob(store, state)
	if err != nil {
		t.Fatal(err)
	}
	if three.InputFingerprint == one.InputFingerprint {
		t.Fatal("refresh cycle reused old completed job")
	}
}

func TestBlockedHostSleepsWhileHealthySourceCanAdvance(t *testing.T) {
	root := catalogs.Root{URL: "https://example.com/catalog.json", Family: "stac", Publisher: "Synthetic", Countries: []string{}}
	q := frontier.New(1000)
	q.Add(frontier.Entry{Root: root, URL: "https://example.com/blocked"})
	q.Add(frontier.Entry{Root: root, URL: "https://other.example.com/ready"})
	now := time.Now().UTC()
	schedule := map[string]time.Time{"example.com": now.Add(time.Hour)}
	ready := readyFirst(q.Snapshot(), schedule, now)
	if ready.Pending[0].URL != "https://other.example.com/ready" {
		t.Fatal("cooling source stalled a healthy host")
	}
	schedule["other.example.com"] = now.Add(2 * time.Hour)
	ready = readyFirst(q.Snapshot(), schedule, now)
	if ready.Pending[0].URL != "https://example.com/blocked" {
		t.Fatal("all-sleeping frontier did not choose earliest wake time")
	}
}

func TestSnapshotDecoderRejectsDuplicateSecurityFieldsAndExcessiveNesting(t *testing.T) {
	for _, raw := range []string{`{"contact_enabled":true,"contact_enabled":false}`, `{"nested":{"rule":"denied","rule":"allowed"}}`, strings.Repeat("[", 65) + "0" + strings.Repeat("]", 65), `{"cycle":"a"} {"cycle":"b"}`} {
		var value any
		if err := exactJSON([]byte(raw), &value); err == nil {
			t.Fatalf("ambiguous snapshot accepted: %.100s", raw)
		}
	}
}

func TestLocalStorageAndSettlementFailuresDoNotCommitSourceFailureEvents(t *testing.T) {
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	root := catalogs.Root{URL: "https://example.com/catalog.json", Family: "stac", Publisher: "Synthetic", Countries: []string{}}
	boot, err := putJSON(store, bootstrap{Version: "catalog-bootstrap-v1", Profiles: []fetch.Profile{{Origin: "https://example.com"}}, Roots: []catalogs.Root{root}}, 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	q := frontier.New(1000)
	q.Add(frontier.Entry{Root: root, URL: root.URL})
	state := catalogCheckpoint{BootstrapHash: boot.SHA256, ParserVersion: catalogs.ParserVersion, MaxProbes: 2, Frontier: q.Snapshot(), EventRefs: []string{}}
	missing := captureFunc(func(context.Context, string) (fetch.Capture, error) {
		return fetch.Capture{Artifact: platform.Artifact{SHA256: strings.Repeat("a", 64), ByteCount: 1}}, nil
	})
	after, result, err := advanceCatalog(context.Background(), state, missing, store)
	if !os.IsNotExist(err) || len(after.EventRefs) != 0 || result.EventRef != "" {
		t.Fatalf("storage loss became a completed source probe: %+v %v", result, err)
	}
	settlement := captureFunc(func(context.Context, string) (fetch.Capture, error) {
		return fetch.Capture{}, fetch.ErrBudgetSettlement
	})
	after, result, err = advanceCatalog(context.Background(), state, settlement, store)
	if !errors.Is(err, fetch.ErrBudgetSettlement) || len(after.EventRefs) != 0 || result.EventRef != "" {
		t.Fatalf("settlement failure became a completed source probe: %+v %v", result, err)
	}
	for _, failure := range []error{fetch.ErrAdmissionStore, &fetch.AdmissionDelay{Until: time.Now().Add(time.Hour)}} {
		blocked := captureFunc(func(context.Context, string) (fetch.Capture, error) { return fetch.Capture{}, failure })
		after, result, err := advanceCatalog(context.Background(), state, blocked, store)
		if !errors.Is(err, failure) || len(after.EventRefs) != 0 || result.EventRef != "" {
			t.Fatalf("shared admission failure consumed a catalog URL: %+v %v", result, err)
		}
	}
}
