package catalogs

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func fixture(family string) (Root, fetch.Capture) {
	u := "https://example.com/catalog.json"
	if family == "ckan" {
		u = "https://example.com/api/3/action/package_search?q=business&rows=2&start=0"
	}
	return Root{URL: u, Family: family, Publisher: "Synthetic publisher", Countries: []string{"CA"}}, fetch.Capture{SourceURL: u, CapturedAt: time.Date(2026, 10, 20, 0, 0, 0, 0, time.UTC), Artifact: platform.Artifact{SHA256: strings.Repeat("a", 64)}}
}

func parseFixture(root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	h := sha256.Sum256(data)
	capture.Artifact = platform.Artifact{SHA256: hex.EncodeToString(h[:]), ByteCount: int64(len(data))}
	return Parse(root, capture, data, mission)
}

func TestCatalogFamiliesAndReplay(t *testing.T) {
	for _, test := range []struct {
		family, body      string
		candidates, links int
	}{
		{"ckan", `{"success":true,"result":{"count":3,"results":[{"id":"one","title":"Business licenses","resources":[{"id":"csv","url":"/file.csv"}],"license_id":"test-license"},{"id":"private","title":"Private","private":true,"resources":[{"url":"/private.csv"}]}]}}`, 1, 1},
		{"stac", `{"stac_version":"1.1.0","type":"Collection","id":"places","license":"CC-BY-4.0","assets":{"z":{"href":"https://cdn.example.com/z.parquet"},"a":{"href":"./a.parquet"}},"links":[{"rel":"child","href":"./child.json"},{"rel":"self","href":"./catalog.json"},{"rel":"next","href":"./post","method":"POST"}]}`, 2, 1},
		{"dcat-us", `{"dataset":[{"identifier":"one","title":"Public premises","license":"https://example.com/license","distribution":[{"downloadURL":"./data.csv"},{"accessURL":"./landing"}]}]}`, 2, 0},
	} {
		t.Run(test.family, func(t *testing.T) {
			root, capture := fixture(test.family)
			page, err := parseFixture(root, capture, []byte(test.body), "70000000-0000-4000-8000-000000000001")
			if err != nil {
				t.Fatal(err)
			}
			if len(page.Candidates) != test.candidates || len(page.Links) != test.links {
				t.Fatalf("page: %+v", page)
			}
			for _, candidate := range page.Candidates {
				if candidate.PolicyStatus != "unknown" || candidate.Granularity != "unknown" || candidate.PolicyRule != nil || candidate.LicenseEvidenceRef != nil {
					t.Fatal("metadata inferred admission")
				}
			}
			if test.family == "dcat-us" && page.Candidates[1].DistributionURL != nil {
				t.Fatal("accessURL promoted to downloadURL")
			}
			if test.family == "ckan" && !strings.Contains(page.Links[0].URL, "start=2") {
				t.Fatal("pagination cursor failed")
			}
			again, err := parseFixture(root, capture, []byte(test.body), "70000000-0000-4000-8000-000000000001")
			a, _ := json.Marshal(page)
			b, _ := json.Marshal(again)
			if err != nil || string(a) != string(b) {
				t.Fatal("nondeterministic parse")
			}
		})
	}
}

func TestMalformedCatalogsAndBoundedParsing(t *testing.T) {
	for _, test := range []struct{ family, body string }{
		{"ckan", `{"success":false,"result":{"count":0,"results":[]}}`},
		{"ckan", `{"success":true,"result":{"count":0}}`},
		{"ckan", `{"success":true,"success":false}`},
		{"stac", `{"type":"Catalog","id":"missing-version"}`},
		{"stac", `{"stac_version":"1.0.0","type":"Catalog","id":"x"} {}`},
		{"dcat-us", `{"dataset":"not-an-array"}`},
		{"dcat-us", `{}`},
		{"dcat-us", `{"dataset":[] , "deep":` + strings.Repeat("[", 40) + "0" + strings.Repeat("]", 40) + "}"},
	} {
		root, capture := fixture(test.family)
		if _, err := parseFixture(root, capture, []byte(test.body), "mission"); err == nil {
			t.Errorf("accepted malformed %s %s", test.family, test.body)
		}
	}
}

func TestPrivateDistributionAndCatalogLinksAreNotPromoted(t *testing.T) {
	root, capture := fixture("stac")
	page, err := parseFixture(root, capture, []byte(`{"stac_version":"1.0.0","type":"Catalog","id":"x","assets":{"bad":{"href":"http://169.254.169.254/latest"}},"links":[{"rel":"child","href":"http://127.0.0.1/"},{"rel":"child","href":"https://new.example.com/catalog.json"}]}`), "mission")
	if err != nil {
		t.Fatal(err)
	}
	if len(page.Candidates) != 0 || len(page.Links) != 1 {
		t.Fatalf("unsafe metadata URL: %+v", page)
	}
}

func TestLatestReleaseAndArtifactIntegrity(t *testing.T) {
	root, capture := fixture("stac")
	data := []byte(`{"stac_version":"1.1.0","type":"Catalog","id":"releases","links":[{"rel":"child","href":"./old/catalog.json"},{"rel":"child","href":"./current/catalog.json","latest":true}]}`)
	page, err := parseFixture(root, capture, data, "mission")
	if err != nil || len(page.Links) != 1 || !strings.Contains(page.Links[0].URL, "/current/") {
		t.Fatalf("latest release not frozen: %+v %v", page, err)
	}
	if _, err := Parse(root, capture, data, "mission"); err == nil {
		t.Fatal("mismatching raw bytes/hash accepted")
	}
	conflict := []byte(`{"stac_version":"1.1.0","type":"Catalog","id":"releases","links":[{"rel":"child","href":"./one","latest":true},{"rel":"child","href":"./two","latest":true}]}`)
	if _, err := parseFixture(root, capture, conflict, "mission"); err == nil {
		t.Fatal("conflicting latest releases accepted")
	}
}

func TestQueryFamiliesDeduplicateCandidatesAndLegacyReplayKeepsOriginalIDs(t *testing.T) {
	root, capture := fixture("ckan")
	root.QueryTerms = []string{`"business directory"`, `"licensed contractors"`}
	starts := root.StartURLs()
	if len(starts) != 2 || starts[0] == starts[1] {
		t.Fatalf("query expansion: %v", starts)
	}
	body := []byte(`{"success":true,"result":{"count":1,"results":[{"id":"same-dataset","title":"Business directory","resources":[{"url":"https://files.example.com/rows.csv"}]}]}}`)
	hash := sha256.Sum256(body)
	capture.Artifact = platform.Artifact{SHA256: hex.EncodeToString(hash[:]), ByteCount: int64(len(body))}
	capture.SourceURL = starts[0]
	first, err := Parse(root, capture, body, "mission")
	if err != nil {
		t.Fatal(err)
	}
	capture.SourceURL = starts[1]
	second, err := Parse(root, capture, body, "mission")
	if err != nil {
		t.Fatal(err)
	}
	if first.Candidates[0].CandidateID != second.Candidates[0].CandidateID {
		t.Fatal("query observations split source identity")
	}
	legacy, err := ParseVersion("catalog-parser-v1", root, capture, body, "mission")
	if err != nil {
		t.Fatal(err)
	}
	c := legacy.Candidates[0]
	expected := candidateID("mission", root.URL, "same-dataset", capture.SourceURL, *c.DistributionURL)
	if c.CandidateID != expected || c.CandidateID == second.Candidates[0].CandidateID {
		t.Fatal("legacy candidate identity changed")
	}
}

func TestEmptyCKANPhraseQueryBroadensOnceWithoutUnboundedRetries(t *testing.T) {
	root, capture := fixture("ckan")
	capture.SourceURL = "https://example.com/api/3/action/package_search?q=%22business+directory%22+OR+%22industry+directory%22&rows=2&start=0"
	body := []byte(`{"success":true,"result":{"count":0,"results":[]}}`)
	page, err := parseFixture(root, capture, body, "mission")
	if err != nil || len(page.Links) != 1 || page.Links[0].Relation != "query_refinement" || !strings.Contains(page.Links[0].URL, "q=directory") {
		t.Fatalf("empty query was not refined: %+v %v", page, err)
	}
	capture.SourceURL = page.Links[0].URL
	page, err = parseFixture(root, capture, body, "mission")
	if err != nil || len(page.Links) != 0 {
		t.Fatalf("single-token empty query looped: %+v %v", page, err)
	}
}

func TestPublisherPortalsHaveCapturedPointersAndKeepLegacyReplay(t *testing.T) {
	root, capture := fixture("ckan")
	body := []byte(`{"success":true,"result":{"count":1,"results":[{"id":"one","title":"Food premises","organization":{"title":"OpenDataNI","description":"[OpenDataNI] (https://www.opendatani.gov.uk) and https://www.opendatani.gov.uk/ plus http://127.0.0.1/ and https://not-a-portal.example.com/dataset/one"},"resources":[{"url":"/rows.csv"}]}]}}`)
	hash := sha256.Sum256(body)
	capture.Artifact = platform.Artifact{SHA256: hex.EncodeToString(hash[:]), ByteCount: int64(len(body))}
	page, err := Parse(root, capture, body, "mission")
	if err != nil || len(page.Links) != 1 {
		t.Fatalf("publisher link extraction: %+v %v", page, err)
	}
	link := page.Links[0]
	if link.URL != "https://www.opendatani.gov.uk" || link.Family != "publisher" || link.Relation != "publisher_portal" || link.Publisher != "OpenDataNI" || link.EvidencePointer != "/result/results/0/organization/description" {
		t.Fatalf("invented publisher lineage: %+v", link)
	}
	old, err := ParseVersion("catalog-parser-v3", root, capture, body, "mission")
	if err != nil || len(old.Links) != 0 {
		t.Fatal("v3 replay grew new publisher links")
	}
	capture.SourceURL = "https://canonical.example.com/api/3/action/package_search?q=business&rows=2&start=0"
	current, err := Parse(root, capture, body, "mission")
	if err != nil {
		t.Fatal(err)
	}
	if current.Candidates[0].CatalogURL != capture.SourceURL {
		t.Fatal("redirected metadata has a different provenance origin than its candidate")
	}
	old, err = ParseVersion("catalog-parser-v3", root, capture, body, "mission")
	if err != nil || old.Candidates[0].CatalogURL != root.URL {
		t.Fatal("v3 catalog provenance changed")
	}
	if links := publisherPortals(strings.Repeat("x", 65537)); len(links) != 0 {
		t.Fatal("oversized publisher prose scanned")
	}
}
