package catalogs

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func bramptonMetadata() map[string]any {
	return map[string]any{"id": "3cd59a895f404612b57e4c84fc8931be", "title": BramptonTitle, "type": "Feature Service", "access": "public", "owner": "BramptonMaps", "orgId": "rl7ACuZkiFsmDA2g", "url": strings.TrimSuffix(BramptonService, "/query"), "licenseInfo": BramptonLicense}
}

func TestBramptonCompletePartitionsHaveDistinctStableIdentitiesAndExactRightsScope(t *testing.T) {
	root, capture := fixture(BramptonFamily)
	root.URL, root.Publisher, capture.SourceURL = BramptonItem, BramptonPublisher, BramptonItem
	body, _ := json.Marshal(bramptonMetadata())
	page, err := parseFixture(root, capture, body, "70000000-0000-4000-8000-000000000001")
	if err != nil || len(page.Candidates) != 16 {
		t.Fatalf("Brampton metadata: %v", err)
	}
	var policy SourcePolicy
	encoded, _ := os.ReadFile("../../config/discovery/source-policy.v1.json")
	if err = json.Unmarshal(encoded, &policy); err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for i, candidate := range page.Candidates {
		if seen[candidate.CandidateID] || !IsBramptonPartition(candidate) || *candidate.DistributionURL != BramptonPartitionURL(i) {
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

func TestBramptonChangedPublisherLicenseOrResourceCannotGenerateBusinessCandidates(t *testing.T) {
	for _, field := range []string{"id", "title", "type", "access", "owner", "orgId", "url", "licenseInfo"} {
		t.Run(field, func(t *testing.T) {
			root, capture := fixture(BramptonFamily)
			root.URL, root.Publisher, capture.SourceURL = BramptonItem, BramptonPublisher, BramptonItem
			item := bramptonMetadata()
			item[field] = "unreviewed"
			body, _ := json.Marshal(item)
			if page, err := parseFixture(root, capture, body, "mission"); err == nil || len(page.Candidates) != 0 {
				t.Fatal("changed metadata accepted")
			}
		})
	}
}
