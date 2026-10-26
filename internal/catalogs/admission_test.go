package catalogs

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func TestReviewedOntarioBusinessRuleUsesCapturedPublisherAndExcludesIndividuals(t *testing.T) {
	raw, err := os.ReadFile("../../config/discovery/source-policy.v1.json")
	if err != nil {
		t.Fatal(err)
	}
	var policy SourcePolicy
	if err := json.Unmarshal(raw, &policy); err != nil {
		t.Fatal(err)
	}
	c, _, _ := sourceFixture()
	c.Title = "Select Licence and Registration Data"
	c.Publisher = "Government and Consumer Services"
	c.CatalogURL = "https://data.ontario.ca/api/3/action/package_search?q=select+licence+registration"
	c.Extensions["acquisition.declared_license"] = "OGL-ON-1.0"
	u := "https://data.ontario.ca/dataset/synthetic/resource/synthetic/mpbsdp-licensed_businesses-en.csv"
	c.DistributionURL = &u
	now := time.Date(2026, 10, 25, 0, 0, 0, 0, time.UTC)
	if got := policy.PermitPreview(c, now); got.Status != "preview_allowed" {
		t.Fatalf("reviewed business schema source blocked: %+v", got)
	}
	u = strings.Replace(u, "licensed_businesses", "licensed_individuals", 1)
	if got := policy.PermitPreview(c, now); got.Status != "rejected" || got.Approval != nil {
		t.Fatalf("individual file inherited business rule: %+v", got)
	}
}

func sourceFixture() (Candidate, SourcePolicy, time.Time) {
	now := time.Date(2026, 10, 20, 0, 0, 0, 0, time.UTC)
	u := "https://files.example.com/businesses.csv"
	c := Candidate{CandidateID: "70000000-0000-4000-8000-000000000001", Title: "Business establishments", Publisher: "Synthetic publisher",
		CatalogURL: "https://catalog.example.com/api/3/action/package_search", DistributionURL: &u, MetadataHash: strings.Repeat("a", 64),
		Extensions: map[string]any{"acquisition.declared_license": "synthetic-reviewed-license", "acquisition.dataset_id": "synthetic-id"}, PolicyStatus: "unknown"}
	p := SourcePolicy{Version: "source-preview-policy-v1", Rules: []SourceRule{{ID: "synthetic-v1", CatalogOrigin: "https://catalog.example.com", Publisher: c.Publisher,
		LicenseIDs: []string{"synthetic-reviewed-license"}, DistributionOrigins: []string{"https://files.example.com"},
		PolicyEvidenceURL: "https://catalog.example.com/terms", ValidUntil: now.Add(time.Hour), AttributionNotice: "Synthetic notice"}}}
	return c, p, now
}

func TestScopedDistributionURLsDoNotAuthorizeOverlappingSubsetFiles(t *testing.T) {
	c, p, now := sourceFixture()
	p.Rules[0].DistributionURLs = []string{*c.DistributionURL}
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	if got := p.PermitPreview(c, now); got.Status != "preview_allowed" {
		t.Fatalf("exact source rejected: %+v", got)
	}
	u := "https://files.example.com/overlapping-subset.csv"
	c.DistributionURL = &u
	if got := p.PermitPreview(c, now); got.Approval != nil {
		t.Fatal("unreviewed subset inherited approval")
	}
	p.Rules[0].DistributionURLs = []string{"https://other.example.com/source.csv"}
	if err := p.Validate(); err == nil {
		t.Fatal("URL outside allowed origins was accepted")
	}
}

func TestSourcePolicyRequiresExactCurrentRightsAndOrigin(t *testing.T) {
	c, p, now := sourceFixture()
	got := p.PermitPreview(c, now)
	if got.Status != "preview_allowed" || got.Candidate.PolicyStatus != "allowed" || got.Approval == nil || got.Candidate.LicenseEvidenceRef == nil {
		t.Fatalf("valid fixture rejected: %+v", got)
	}
	for _, kind := range []string{"unknown_license", "unknown_publisher", "unknown_catalog", "expired", "conflict", "missing_lineage", "denied", "wrong_origin"} {
		t.Run(kind, func(t *testing.T) {
			c, p, now := sourceFixture()
			switch kind {
			case "unknown_license":
				c.Extensions["acquisition.declared_license"] = "invented permission"
			case "unknown_publisher":
				c.Publisher = "Other publisher"
			case "unknown_catalog":
				c.CatalogURL = "https://other.example.com/catalog.json"
			case "expired":
				now = p.Rules[0].ValidUntil
			case "conflict":
				r := p.Rules[0]
				r.ID = "conflicting-v1"
				p.Rules = append(p.Rules, r)
			case "missing_lineage":
				c.MetadataHash = "bad"
			case "denied":
				c.PolicyStatus = "denied"
			case "wrong_origin":
				u := "https://other.example.com/rows.csv"
				c.DistributionURL = &u
			}
			got := p.PermitPreview(c, now)
			if got.Status != "quarantined" || got.Approval != nil {
				t.Fatalf("invalid admission %s: %+v", kind, got)
			}
		})
	}
}

func TestAggregateAndUnsupportedDistributionsGetTraceableDispositions(t *testing.T) {
	c, p, now := sourceFixture()
	c.Title = "Enterprises by revenue size group"
	if got := p.PermitPreview(c, now); got.Status != "rejected" || got.Reasons[0] != "aggregate_metadata" {
		t.Fatalf("aggregate accepted: %+v", got)
	}
	c.Title = "Business establishments"
	u := "https://files.example.com/data.zip"
	c.DistributionURL = &u
	if got := p.PermitPreview(c, now); got.Status != "deferred" {
		t.Fatalf("archive accepted: %+v", got)
	}
	c.DistributionURL = nil
	if got := p.PermitPreview(c, now); got.Status != "deferred" {
		t.Fatalf("missing distribution: %+v", got)
	}
}

func TestIndividualResourceCannotInheritBusinessDatasetPermission(t *testing.T) {
	c, p, now := sourceFixture()
	u := "https://files.example.com/licensed_individuals.csv"
	c.DistributionURL = &u
	got := p.PermitPreview(c, now)
	if got.Status != "rejected" || got.Reasons[0] != "individual_or_nonbusiness_inventory" || got.Approval != nil {
		t.Fatalf("individual inventory inherited business permission: %+v", got)
	}
}

func TestRDFDistributionUsesSameExactRightsPolicy(t *testing.T) {
	c, p, now := sourceFixture()
	c.Extensions["acquisition.family"] = "dcat-rdf"
	a := p.PermitPreview(c, now)
	if a.Status != "preview_allowed" || a.Approval == nil {
		t.Fatalf("RDF permitted rule did not apply: %+v", a)
	}
	c.Extensions["acquisition.declared_license"] = "unreviewed-license"
	if denied := p.PermitPreview(c, now); denied.Status != "quarantined" || denied.Approval != nil {
		t.Fatal("RDF inferred rights")
	}
}
