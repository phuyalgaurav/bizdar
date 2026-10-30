package catalogs

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func strathconaMetadata() map[string]any {
	return map[string]any{"id": "1cccda52dbfc4e3080a17bc9b374746c", "title": StrathconaTitle, "type": "Feature Service", "access": "public", "owner": "OpenData_Publisher", "orgId": "B7ZrK1Hv4P1dsm9R", "url": strings.TrimSuffix(StrathconaService, "/0/query"), "licenseInfo": StrathconaLicenseURL}
}

func TestStrathconaCompletePartitionsHaveDistinctStableIdentitiesAndExactRightsScope(t *testing.T) {
	root, capture := fixture(StrathconaFamily)
	root.URL, root.Publisher, capture.SourceURL = StrathconaItem, StrathconaPublisher, StrathconaItem
	body, _ := json.Marshal(strathconaMetadata())
	page, err := parseFixture(root, capture, body, "70000000-0000-4000-8000-000000000001")
	if err != nil || len(page.Candidates) != 16 {
		t.Fatalf("Strathcona metadata: %v", err)
	}
	var policy SourcePolicy
	encoded, _ := os.ReadFile("../../config/discovery/source-policy.v1.json")
	if err = json.Unmarshal(encoded, &policy); err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for i, candidate := range page.Candidates {
		if seen[candidate.CandidateID] || !IsStrathconaPartition(candidate) || *candidate.DistributionURL != StrathconaPartitionURL(i) {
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

func TestStrathconaChangedPublisherLicenseOrResourceCannotGenerateBusinessCandidates(t *testing.T) {
	for _, field := range []string{"id", "title", "type", "access", "owner", "orgId", "url", "licenseInfo"} {
		t.Run(field, func(t *testing.T) {
			root, capture := fixture(StrathconaFamily)
			root.URL, root.Publisher, capture.SourceURL = StrathconaItem, StrathconaPublisher, StrathconaItem
			item := strathconaMetadata()
			item[field] = "unreviewed"
			body, _ := json.Marshal(item)
			if page, err := parseFixture(root, capture, body, "mission"); err == nil || len(page.Candidates) != 0 {
				t.Fatal("changed metadata accepted")
			}
		})
	}
}
