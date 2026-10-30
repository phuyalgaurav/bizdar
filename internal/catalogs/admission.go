package catalogs

import (
	"errors"
	"net/url"
	"path"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

// SourcePolicy is trusted operator configuration, not publisher/model output.
// Rules authorize bounded research previews only. Dataset/entity admission still
// requires a valid complete preview, granularity/mapping checks and row audits.
type SourcePolicy struct {
	Version string       `json:"version"`
	Rules   []SourceRule `json:"rules"`
}

type SourceRule struct {
	ID                  string    `json:"id"`
	CatalogOrigin       string    `json:"catalog_origin"`
	Publisher           string    `json:"publisher"`
	LicenseIDs          []string  `json:"license_ids"`
	DistributionOrigins []string  `json:"distribution_origins"`
	DistributionURLs    []string  `json:"distribution_urls,omitempty"`
	PolicyEvidenceURL   string    `json:"policy_evidence_url"`
	ValidUntil          time.Time `json:"valid_until"`
	AttributionNotice   string    `json:"attribution_notice"`
	LegacyTextEncoding  string    `json:"legacy_text_encoding,omitempty"`
}

type Admission struct {
	Status    string                 `json:"status"`
	Reasons   []string               `json:"reasons"`
	Format    string                 `json:"format,omitempty"`
	Candidate Candidate              `json:"candidate"`
	Approval  *fetch.PreviewApproval `json:"approval,omitempty"`
}

var aggregateTitle = regexp.MustCompile(`(?i)\b(statistics|indicators|percentage|counts|number of businesses|by revenue size|by industry)\b`)
var individualTitle = regexp.MustCompile(`(?i)\bindividuals?\b|licensed_individuals`)

func (p SourcePolicy) Validate() error {
	if p.Version != "source-preview-policy-v1" || len(p.Rules) > 100 {
		return errors.New("invalid source policy version/rule limit")
	}
	seen := map[string]bool{}
	for _, r := range p.Rules {
		if r.ID == "" || len(r.ID) > 100 || seen[r.ID] || r.Publisher == "" || len(r.LicenseIDs) == 0 || len(r.LicenseIDs) > 20 ||
			len(r.DistributionOrigins) == 0 || len(r.DistributionOrigins) > 20 || r.ValidUntil.IsZero() || r.AttributionNotice == "" {
			return errors.New("invalid or duplicate source rule")
		}
		seen[r.ID] = true
		if len(r.DistributionURLs) > 100 {
			return errors.New("source distribution URL limit exceeded")
		}
		for _, raw := range r.DistributionURLs {
			u, err := fetch.ParseURL(raw)
			if err != nil || u.String() != raw || !slices.Contains(r.DistributionOrigins, origin(raw)) {
				return errors.New("source distribution URL outside approved origins")
			}
		}
		if r.LegacyTextEncoding != "" && r.LegacyTextEncoding != "cp1252" {
			return errors.New("unsupported source text encoding")
		}
		for _, origin := range append([]string{r.CatalogOrigin}, r.DistributionOrigins...) {
			u, err := fetch.ParseURL(origin)
			if err != nil || u.Path != "" || u.RawQuery != "" || u.String() != origin {
				return errors.New("source rule requires normalized public origins")
			}
		}
		if _, err := fetch.ParseURL(r.PolicyEvidenceURL); err != nil {
			return errors.New("source rule evidence URL invalid")
		}
		for _, id := range r.LicenseIDs {
			if strings.TrimSpace(id) == "" {
				return errors.New("empty source license identifier")
			}
		}
	}
	return nil
}

func origin(raw string) string {
	u, err := fetch.ParseURL(raw)
	if err != nil {
		return ""
	}
	return u.Scheme + "://" + u.Host
}

// PermitPreview must receive a candidate freshly reconstructed from the verified
// metadata artifact. Saved manifest fields and self-declared policy_status alone
// are not authorization. Missing rights/profile stays quarantined without I/O.
func (p SourcePolicy) PermitPreview(c Candidate, now time.Time) Admission {
	a := Admission{Status: "quarantined", Reasons: []string{}, Candidate: c}
	stop := func(reason string) Admission { a.Reasons = append(a.Reasons, reason); return a }
	if err := p.Validate(); err != nil {
		return stop("invalid_policy_configuration")
	}
	if c.PolicyStatus == "denied" {
		return stop("source_policy_denied")
	}
	distributionURL := ""
	if c.DistributionURL != nil {
		distributionURL = *c.DistributionURL
	}
	if c.Granularity == "other_entities" || individualTitle.MatchString(c.Title+" "+stringValue(c.Extensions["acquisition.distribution_title"])+" "+distributionURL) {
		a.Status = "rejected"
		return stop("individual_or_nonbusiness_inventory")
	}
	if aggregateTitle.MatchString(c.Title) || c.Granularity == "aggregate_statistics" {
		a.Status = "rejected"
		return stop("aggregate_metadata")
	}
	if c.DistributionURL == nil {
		a.Status = "deferred"
		return stop("no_download_distribution")
	}
	u, err := fetch.ParseURL(*c.DistributionURL)
	if err != nil {
		return stop("unsafe_distribution_url")
	}
	// Do not infer a parser from a landing URL or a server-supplied filename.
	switch strings.ToLower(path.Ext(u.Path)) {
	case ".xlsx":
		a.Format = "xlsx"
	case ".csv":
		a.Format = "csv"
	case ".json":
		a.Format = "json"
	case ".jsonl", ".ndjson":
		a.Format = "jsonl"
	case ".geojson":
		a.Format = "geojson"
	default:
		if IsYorkPartition(c) || IsBramptonPartition(c) || IsStrathconaPartition(c) {
			a.Format = "geojson"
			break
		}
		a.Status = "deferred"
		return stop("unsupported_distribution_format")
	}
	license, _ := c.Extensions["acquisition.declared_license"].(string)
	if license == "" {
		return stop("missing_license_metadata")
	}
	matched := []SourceRule{}
	for _, r := range p.Rules {
		if origin(c.CatalogURL) == r.CatalogOrigin && c.Publisher == r.Publisher && slices.Contains(r.LicenseIDs, license) &&
			(len(r.DistributionURLs) == 0 || slices.Contains(r.DistributionURLs, *c.DistributionURL)) {
			matched = append(matched, r)
		}
	}
	if len(matched) == 0 {
		return stop("unrecognized_source_rights")
	}
	if len(matched) != 1 {
		return stop("conflicting_source_rules")
	}
	r := matched[0]
	if !now.Before(r.ValidUntil) {
		return stop("source_policy_expired")
	}
	if !slices.Contains(r.DistributionOrigins, origin(u.String())) {
		return stop("unapproved_distribution_origin")
	}
	ref := "urn:sha256:" + c.MetadataHash + "#dataset=" + url.QueryEscape(stringValue(c.Extensions["acquisition.dataset_id"]))
	if !hashPattern.MatchString(c.MetadataHash) || stringValue(c.Extensions["acquisition.dataset_id"]) == "" {
		return stop("missing_metadata_lineage")
	}
	rule := p.Version + ":" + r.ID
	a.Candidate.PolicyStatus = "allowed"
	a.Candidate.PolicyRule = &rule
	a.Candidate.LicenseEvidenceRef = &ref
	a.Status = "preview_allowed"
	a.Approval = &fetch.PreviewApproval{Rule: rule, EvidenceRef: ref, Origins: append([]string{}, r.DistributionOrigins...),
		ValidUntil: r.ValidUntil, Format: a.Format}
	return a
}

var hashPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)

func stringValue(value any) string { s, _ := value.(string); return s }
