package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/catalogs"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type previewFunc func(context.Context, string, fetch.PreviewApproval) (fetch.Capture, error)

func (f previewFunc) GetPreview(ctx context.Context, u string, a fetch.PreviewApproval) (fetch.Capture, error) {
	return f(ctx, u, a)
}

func TestSourceAndPolicySnapshotsSurviveConfigurationFileChanges(t *testing.T) {
	dir := t.TempDir()
	store, err := platform.NewArtifactStoreWithPolicy(filepath.Join(dir, "artifacts"), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	body := []byte(`{"dataset":[{"identifier":"source-one","title":"Business establishments","distribution":[{"downloadURL":"https://files.example.com/rows.csv"}]}]}`)
	artifact, err := store.Put(bytes.NewReader(body), 8<<20)
	if err != nil {
		t.Fatal(err)
	}
	root := catalogs.Root{URL: "https://catalog.example.com/data.json", Family: "dcat-us", Publisher: "Synthetic", Countries: []string{}}
	capture := fetch.Capture{RequestedURL: root.URL, SourceURL: root.URL, CapturedAt: time.Now().UTC(), MIMEType: "application/json", Artifact: artifact}
	page, err := catalogs.Parse(root, capture, body, "70000000-0000-4000-8000-000000000001")
	if err != nil {
		t.Fatal(err)
	}
	source := report{Version: "catalog-run-v1", ParserVersion: catalogs.ParserVersion, BootstrapHash: "synthetic-bootstrap", Mission: "70000000-0000-4000-8000-000000000001", Events: []event{{Entry: frontier.Entry{Root: root, URL: root.URL}, Capture: capture, Page: page}}}
	sourceBytes, _ := json.Marshal(source)
	policyBytes := []byte("{\"version\":\"source-preview-policy-v1\",\"rules\":[]}\n")
	sourcePath, policyPath := filepath.Join(dir, "source.json"), filepath.Join(dir, "policy.json")
	if err := os.WriteFile(sourcePath, sourceBytes, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(policyPath, policyBytes, 0600); err != nil {
		t.Fatal(err)
	}
	_, _, sourceHash, policyHash, err := loadPreviewSource(bootstrap{}, "synthetic-bootstrap", sourcePath, policyPath, store)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(policyPath, []byte("replaced"), 0600); err != nil {
		t.Fatal(err)
	}
	retained, err := store.Read(policyHash, 1<<20)
	if err != nil || !bytes.Equal(retained, policyBytes) {
		t.Fatal("original policy bytes were not retained")
	}
	retained, err = store.Read(sourceHash, 32<<20)
	expected := sha256.Sum256(sourceBytes)
	if err != nil || !bytes.Equal(retained, sourceBytes) || sourceHash != hex.EncodeToString(expected[:]) {
		t.Fatal("source snapshot bytes/hash changed")
	}
}

func TestPreviewPlanningAndAcquisitionAreBoundedAndFailureIsolated(t *testing.T) {
	now := time.Now().UTC()
	u := "https://files.example.com/rows.csv"
	policy := catalogs.SourcePolicy{Version: "source-preview-policy-v1", Rules: []catalogs.SourceRule{{ID: "synthetic", CatalogOrigin: "https://catalog.example.com", Publisher: "Synthetic", LicenseIDs: []string{"test-license"}, DistributionOrigins: []string{"https://files.example.com"}, PolicyEvidenceURL: "https://catalog.example.com/terms", ValidUntil: now.Add(time.Hour), AttributionNotice: "Synthetic"}}}
	c := catalogs.Candidate{CandidateID: "one", Title: "Business establishments", Publisher: "Synthetic", CatalogURL: "https://catalog.example.com/catalog.json", DistributionURL: &u, MetadataHash: strings.Repeat("a", 64), Extensions: map[string]any{"acquisition.dataset_id": "one", "acquisition.declared_license": "test-license"}}
	other := c
	other.CandidateID = "two"
	third := c
	third.CandidateID = "three"
	source := report{Events: []event{{Page: catalogs.Page{Candidates: []catalogs.Candidate{c, c, other, third}}}}}
	planned, err := planPreviews(source, policy, "source-hash", "policy-hash", now)
	if err != nil || len(planned.Results) != 3 {
		t.Fatalf("preview plan: %+v %v", planned, err)
	}
	calls := 0
	client := previewFunc(func(context.Context, string, fetch.PreviewApproval) (fetch.Capture, error) {
		calls++
		if calls == 1 {
			return fetch.Capture{}, errors.New("synthetic download failure")
		}
		return fetch.Capture{MIMEType: "text/csv"}, nil
	})
	acquired := acquirePreviews(context.Background(), planned, 2, client)
	if calls != 2 || acquired.Results[0].Status != "fetch_failed" || acquired.Results[1].Status != "captured" || acquired.Results[2].Status != "pending" || acquired.StopReason != "preview_probe_limit" {
		t.Fatalf("preview failure isolation: %+v", acquired)
	}
	// A later bounded batch advances past an admitted capture without spending
	// another request on it. The remaining candidate is still explicitly pending.
	skipped, err := previewSkips(planned, []string{"one"})
	if err != nil {
		t.Fatal(err)
	}
	calls = 0
	resumed := acquirePreviews(context.Background(), planned, 1, previewFunc(func(context.Context, string, fetch.PreviewApproval) (fetch.Capture, error) {
		calls++
		return fetch.Capture{MIMEType: "text/csv"}, nil
	}), skipped)
	if calls != 1 || resumed.Results[0].Status != "pending" || resumed.Results[1].Status != "captured" || resumed.Results[2].Status != "pending" {
		t.Fatalf("preview resume repeated or lost a candidate: %+v", resumed)
	}
	for _, ids := range [][]string{{"unknown"}, {"one", "one"}} {
		if _, err := previewSkips(planned, ids); err == nil {
			t.Fatal("invalid preview skip accepted")
		}
	}
}
