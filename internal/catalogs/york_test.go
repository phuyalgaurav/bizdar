package catalogs

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func yorkMetadata() map[string]any {
	return map[string]any{"id": "af0ce4be5afc4864b0c3c1f601ec8fe8", "title": "Business Directory 2024", "type": "Feature Service", "access": "public", "owner": "YorkMunicipalGovt", "orgId": "GzvOwaQBbX7KLiuG", "url": strings.TrimSuffix(YorkService, "/1/query"), "licenseInfo": `Please refer to "York Region Open Data Licence", searchable on this website.`}
}

func TestYorkCompletePartitionsHaveDistinctStableIdentitiesAndExactRightsScope(t *testing.T) {
	root, capture := fixture(YorkFamily)
	root.URL, root.Publisher, capture.SourceURL = YorkItem, YorkPublisher, YorkItem
	body, _ := json.Marshal(yorkMetadata())
	page, err := parseFixture(root, capture, body, "70000000-0000-4000-8000-000000000001")
	if err != nil || len(page.Candidates) != 64 {
		t.Fatalf("York metadata: %v", err)
	}
	var policy SourcePolicy
	encoded, _ := os.ReadFile("../../config/discovery/source-policy.v1.json")
	if err = json.Unmarshal(encoded, &policy); err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for i, candidate := range page.Candidates {
		if seen[candidate.CandidateID] || !IsYorkPartition(candidate) || *candidate.DistributionURL != YorkPartitionURL(i) {
			t.Fatal("unstable or unscoped partition")
		}
		seen[candidate.CandidateID] = true
		got := policy.PermitPreview(candidate, time.Date(2026, 10, 29, 0, 0, 0, 0, time.UTC))
		if got.Status != "preview_allowed" || got.Format != "geojson" {
			t.Fatalf("partition rejected: %+v", got)
		}
		changed := *candidate.DistributionURL + "&outFields=*"
		candidate.DistributionURL = &changed
		if policy.PermitPreview(candidate, time.Date(2026, 10, 29, 0, 0, 0, 0, time.UTC)).Status == "preview_allowed" {
			t.Fatal("unreviewed fields inherited rights")
		}
	}
}

func TestYorkChangedPublisherLicenseOrResourceCannotGenerateBusinessCandidates(t *testing.T) {
	for _, field := range []string{"id", "title", "type", "access", "owner", "orgId", "url", "licenseInfo"} {
		t.Run(field, func(t *testing.T) {
			root, capture := fixture(YorkFamily)
			root.URL, root.Publisher, capture.SourceURL = YorkItem, YorkPublisher, YorkItem
			item := yorkMetadata()
			item[field] = "unreviewed"
			body, _ := json.Marshal(item)
			if page, err := parseFixture(root, capture, body, "mission"); err == nil || len(page.Candidates) != 0 {
				t.Fatal("changed metadata accepted")
			}
		})
	}
}
