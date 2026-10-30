package main

import (
	"bytes"
	"context"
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

func TestShippedBootstrap(t *testing.T) {
	cfg, hash, err := config("../../config/catalog-bootstrap/roots.v1.json")
	if err != nil || len(cfg.Roots) != 6 || len(hash) != 64 {
		t.Fatalf("bootstrap: %+v %s %v", cfg, hash, err)
	}
}

// A source must survive the same durable queue serialization used by production.
// Direct crawling alone does not exercise Restore's family validation.
func TestShippedBootstrapSurvivesDurableFrontierRoundTrip(t *testing.T) {
	cfg, _, err := config("../../config/catalog-bootstrap/roots.v1.json")
	if err != nil {
		t.Fatal(err)
	}
	q := frontier.New(1000)
	count := 0
	for _, root := range cfg.Roots {
		for _, u := range root.StartURLs() {
			if _, err := q.Add(frontier.Entry{Root: root, URL: u, Relation: "bootstrap"}); err != nil {
				t.Fatal(err)
			}
			count++
		}
	}
	wire, err := json.Marshal(q.Snapshot())
	if err != nil {
		t.Fatal(err)
	}
	var saved frontier.Snapshot
	if err := json.Unmarshal(wire, &saved); err != nil {
		t.Fatal(err)
	}
	restored, err := frontier.Restore(saved)
	if err != nil {
		t.Fatal(err)
	}
	for _, root := range cfg.Roots {
		for range root.StartURLs() {
			entry, ok := restored.Pop()
			if !ok || entry.Root.Family != root.Family || entry.Root.Publisher != root.Publisher {
				t.Fatal("lost root identity during durable replay")
			}
		}
	}
	if _, ok := restored.Pop(); ok || len(saved.Pending) != count {
		t.Fatal("changed frontier membership")
	}
}

func TestManifestDecodingPreservesLargeIntegerMetadata(t *testing.T) {
	path := filepath.Join(t.TempDir(), "manifest.json")
	if err := os.WriteFile(path, []byte(`{"trace":{"counter":9007199254740993}}`), 0600); err != nil {
		t.Fatal(err)
	}
	var decoded map[string]any
	if _, err := readJSON(path, &decoded, 4096); err != nil {
		t.Fatal(err)
	}
	wire, err := json.Marshal(decoded)
	if err != nil || !bytes.Contains(wire, []byte("9007199254740993")) {
		t.Fatalf("manifest rounded exact metadata: %s %v", wire, err)
	}
}

type captureFunc func(context.Context, string) (fetch.Capture, error)

func (f captureFunc) Get(ctx context.Context, u string) (fetch.Capture, error) { return f(ctx, u) }

func TestDeadSourceDoesNotStopHealthySourceAndUnapprovedLinksDefer(t *testing.T) {
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	body := `{"stac_version":"1.1.0","type":"Catalog","id":"healthy","assets":{"one":{"href":"./one.csv"}},"links":[{"rel":"child","href":"./healthy.json"},{"rel":"child","href":"https://unknown.example.com/catalog.json"}]}`
	artifact, err := store.Put(strings.NewReader(body), 4096)
	if err != nil {
		t.Fatal(err)
	}
	cfg := bootstrap{Profiles: []fetch.Profile{{Origin: "https://example.com"}}, Roots: []catalogs.Root{
		{URL: "https://example.com/dead.json", Family: "stac", Publisher: "Synthetic dead", Countries: []string{}},
		{URL: "https://example.com/healthy.json", Family: "stac", Publisher: "Synthetic healthy", Countries: []string{}},
	}}
	calls := 0
	client := captureFunc(func(_ context.Context, u string) (fetch.Capture, error) {
		calls++
		if strings.Contains(u, "dead") {
			return fetch.Capture{}, errors.New("synthetic unavailable source")
		}
		return fetch.Capture{RequestedURL: u, SourceURL: u, CapturedAt: time.Now().UTC(), MIMEType: "application/json", Artifact: artifact}, nil
	})
	r := crawl(context.Background(), cfg, "synthetic-hash", "70000000-0000-4000-8000-000000000001", 10, client, store)
	if len(r.Events) != 2 || calls != 2 || r.Events[0].Error == "" || r.Events[1].Error != "" || len(r.Events[1].Page.Candidates) != 1 || len(r.Events[1].Deferred) != 1 || r.Pending != 0 {
		t.Fatalf("source isolation/dedup/defer failed: %+v", r)
	}
}

func TestOfflineReplayRejectsChangedOutputAndRawBytes(t *testing.T) {
	root := t.TempDir()
	store, err := platform.NewArtifactStoreWithPolicy(filepath.Join(root, "artifacts"), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	artifact, err := store.Put(strings.NewReader(`{"dataset":[{"identifier":"one","title":"Premises","distribution":[{"downloadURL":"/one.csv"}]}]}`), 4096)
	if err != nil {
		t.Fatal(err)
	}
	catalogRoot := catalogs.Root{URL: "https://example.com/data.json", Family: "dcat-us", Publisher: "Synthetic publisher", Countries: []string{}}
	capture := fetch.Capture{RequestedURL: catalogRoot.URL, SourceURL: catalogRoot.URL, CapturedAt: time.Now().UTC(), MIMEType: "application/json", Artifact: artifact}
	data, _ := store.Read(artifact.SHA256, 4096)
	page, err := catalogs.Parse(catalogRoot, capture, data, "70000000-0000-4000-8000-000000000001")
	if err != nil {
		t.Fatal(err)
	}
	r := report{Version: "catalog-run-v1", ParserVersion: catalogs.ParserVersion, Mission: "70000000-0000-4000-8000-000000000001", BootstrapHash: "test-hash",
		Events: []event{{Entry: frontier.Entry{Root: catalogRoot, URL: catalogRoot.URL}, Capture: capture, Page: page}}}
	path := filepath.Join(root, "run.json")
	write := func() {
		content, _ := json.Marshal(r)
		if err := os.WriteFile(path, content, 0600); err != nil {
			t.Fatal(err)
		}
	}
	write()
	again, err := replay(bootstrap{}, "test-hash", path, store)
	if err != nil {
		t.Fatal(err)
	}
	a, _ := json.Marshal(r)
	b, _ := json.Marshal(again)
	if !bytes.Equal(a, b) {
		t.Fatal("replay changed report")
	}
	if _, err := replay(bootstrap{}, "wrong-hash", path, store); err == nil {
		t.Fatal("changed bootstrap accepted")
	}
	r.Events[0].Page.Candidates[0].Title = "Tampered"
	write()
	if _, err := replay(bootstrap{}, "test-hash", path, store); err == nil {
		t.Fatal("tampered candidate accepted")
	}
	r.Events[0].Page = page
	write()
	artifactFile := filepath.Join(root, "artifacts", artifact.Path())
	if err := os.Chmod(artifactFile, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(artifactFile, []byte("corrupt"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := replay(bootstrap{}, "test-hash", path, store); err == nil {
		t.Fatal("corrupt capture accepted")
	}
}

type rdfCaptureFunc captureFunc

func (f rdfCaptureFunc) Get(context.Context, string) (fetch.Capture, error) {
	return fetch.Capture{}, errors.New("JSON transport used for RDF")
}
func (f rdfCaptureFunc) GetRDF(ctx context.Context, u string) (fetch.Capture, error) {
	return f(ctx, u)
}

func TestRDFCatalogTraversalAndOfflineReplay(t *testing.T) {
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	header := `<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dcat="http://www.w3.org/ns/dcat#" xmlns:dct="http://purl.org/dc/terms/">`
	bodies := map[string]string{
		"https://example.com/catalog.rdf": header + `<dcat:Catalog rdf:about="/catalog"><dcat:catalog rdf:resource="/linked.rdf"/><dcat:catalog rdf:resource="https://unknown.example.com/catalog.rdf"/></dcat:Catalog></rdf:RDF>`,
		"https://example.com/linked.rdf":  header + `<dcat:Dataset rdf:about="/dataset"><dct:title>Business directory</dct:title><dcat:distribution rdf:parseType="Resource"><dcat:downloadURL rdf:resource="/business.csv"/></dcat:distribution></dcat:Dataset></rdf:RDF>`,
	}
	calls := 0
	client := rdfCaptureFunc(func(_ context.Context, u string) (fetch.Capture, error) {
		calls++
		a, err := store.Put(strings.NewReader(bodies[u]), 4096)
		return fetch.Capture{RequestedURL: u, SourceURL: u, CapturedAt: time.Now().UTC(), MIMEType: "application/rdf+xml", Artifact: a}, err
	})
	cfg := bootstrap{Profiles: []fetch.Profile{{Origin: "https://example.com"}}, Roots: []catalogs.Root{{URL: "https://example.com/catalog.rdf", Family: "dcat-rdf", Publisher: "Synthetic publisher", Countries: []string{"CA"}}}}
	r := crawl(context.Background(), cfg, "test-hash", "70000000-0000-4000-8000-000000000001", 8, client, store)
	if len(r.Events) != 2 || calls != 2 || r.Events[0].Error != "" || len(r.Events[0].Deferred) != 1 || r.Events[1].Error != "" || len(r.Events[1].Page.Candidates) != 1 || r.Events[1].Entry.Parent != "https://example.com/catalog.rdf" || r.Events[1].Entry.Relation != "catalog" {
		t.Fatalf("RDF traversal: %+v", r)
	}
	if _, err := verifyReplay(r, "test-hash", store); err != nil {
		t.Fatal(err)
	}
	q := frontier.New(8)
	q.Add(r.Events[1].Entry)
	if _, err := frontier.Restore(q.Snapshot()); err != nil {
		t.Fatalf("RDF frontier cannot restart: %v", err)
	}
}

func TestPublisherCatalogRequiresApprovedProtocolAndPreservesTraversalLineage(t *testing.T) {
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	parent := "https://catalog.example.com/api/3/action/package_search?q=food&rows=2&start=0"
	body := `{"success":true,"result":{"count":1,"results":[{"id":"one","title":"Food premises","organization":{"title":"Discovered publisher","description":"Visit https://publisher.example.com and https://unknown.example.com"},"resources":[]}]}}`
	artifact, err := store.Put(strings.NewReader(body), 4096)
	if err != nil {
		t.Fatal(err)
	}
	childBody := `{"success":true,"result":{"count":0,"results":[]}}`
	childArtifact, err := store.Put(strings.NewReader(childBody), 4096)
	if err != nil {
		t.Fatal(err)
	}
	client := captureFunc(func(_ context.Context, u string) (fetch.Capture, error) {
		a := artifact
		if u != parent {
			a = childArtifact
		}
		return fetch.Capture{RequestedURL: u, SourceURL: u, CapturedAt: time.Now().UTC(), MIMEType: "application/json", Artifact: a}, nil
	})
	cfg := bootstrap{Roots: []catalogs.Root{{URL: parent, Family: "ckan", Publisher: "Seed", Countries: []string{"CA"}}}, Profiles: []fetch.Profile{{Origin: "https://catalog.example.com"}, {Origin: "https://publisher.example.com", DiscoveryFamily: "ckan", DiscoveryCountries: []string{"GB"}}}}
	r := crawl(context.Background(), cfg, "test", "70000000-0000-4000-8000-000000000001", 4, client, store)
	if len(r.Events) != 2 || len(r.Events[0].Deferred) != 1 {
		t.Fatalf("publisher traversal not bounded/admitted: %+v", r)
	}
	child := r.Events[1].Entry
	if child.Relation != "publisher_catalog" || child.Parent != parent || child.Root.Family != "ckan" || child.Root.Publisher != "Discovered publisher" || strings.Join(child.Root.Countries, ",") != "GB" || !strings.HasPrefix(child.URL, "https://publisher.example.com/api/3/action/package_search?") {
		t.Fatalf("wrong publisher/country/edge provenance: %+v", child)
	}
	cfg.Profiles[1].DiscoveryFamily = ""
	r = crawl(context.Background(), cfg, "test", "70000000-0000-4000-8000-000000000001", 4, client, store)
	if len(r.Events) != 1 || len(r.Events[0].Deferred) != 2 {
		t.Fatal("metadata origin alone inferred a catalog protocol")
	}
}
