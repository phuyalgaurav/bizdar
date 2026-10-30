// Package catalogs parses bounded captured metadata. Metadata is untrusted:
// distributions and linked catalogs are candidates, never permission or evidence
// of a business/service defect. DCAT-US JSON and a bounded RDF/XML subset are supported.
package catalogs

import (
	"bytes"
	"crypto/sha1"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

type Root struct {
	URL           string   `json:"url"`
	Family        string   `json:"family"`
	Publisher     string   `json:"publisher"`
	Countries     []string `json:"countries"`
	QueryTerms    []string `json:"query_terms,omitempty"`
	parserVersion string
}

type Candidate struct {
	SchemaVersion      string         `json:"schema_version"`
	CandidateID        string         `json:"candidate_id"`
	MissionID          string         `json:"mission_id"`
	Publisher          string         `json:"publisher"`
	Title              string         `json:"title"`
	CatalogURL         string         `json:"catalog_url"`
	LandingURL         string         `json:"landing_url"`
	DistributionURL    *string        `json:"distribution_url"`
	Countries          []string       `json:"countries"`
	Granularity        string         `json:"granularity"`
	DiscoveredAt       time.Time      `json:"discovered_at"`
	MetadataHash       string         `json:"metadata_hash"`
	PolicyStatus       string         `json:"policy_status"`
	PolicyRule         *string        `json:"policy_rule"`
	LicenseEvidenceRef *string        `json:"license_evidence_ref"`
	Extensions         map[string]any `json:"extensions"`
}

type Link struct {
	URL             string `json:"url"`
	Family          string `json:"family"`
	Relation        string `json:"relation"`
	Publisher       string `json:"publisher,omitempty"`
	EvidencePointer string `json:"evidence_pointer,omitempty"`
}

type Page struct {
	Candidates []Candidate `json:"candidates"`
	Links      []Link      `json:"links"`
}

const ParserVersion = "catalog-parser-v5"

func SupportedParser(version string) bool {
	return version == "catalog-parser-v1" || version == "catalog-parser-v2" || version == "catalog-parser-v3" || version == "catalog-parser-v4" || version == ParserVersion
}

// v5 URL-namespace UUID over a JSON tuple avoids ambiguous concatenation. This
// identifies a source candidate in a mission, not a canonical business identity.
func candidateID(parts ...string) string {
	namespace, _ := hex.DecodeString("6ba7b8119dad11d180b400c04fd430c8")
	input, _ := json.Marshal(parts)
	h := sha1.New()
	h.Write(namespace)
	h.Write(input)
	b := h.Sum(nil)[:16]
	b[6] = b[6]&15 | 80
	b[8] = b[8]&63 | 128
	x := hex.EncodeToString(b)
	return x[:8] + "-" + x[8:12] + "-" + x[12:16] + "-" + x[16:20] + "-" + x[20:]
}

// Preflight bounds nesting, token count, and duplicate keys before typed parsing.
// Provider-specific extra fields remain allowed, but cannot consume unbounded work.
func preflight(data []byte) error {
	if len(data) > 8<<20 {
		return errors.New("catalog metadata exceeds parser limit")
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	tokens := 0
	var value func(int) error
	value = func(depth int) error {
		if depth > 32 {
			return errors.New("catalog nesting exceeds limit")
		}
		tokens++
		if tokens > 200000 {
			return errors.New("catalog token limit exceeded")
		}
		t, err := d.Token()
		if err != nil {
			return err
		}
		if delim, ok := t.(json.Delim); ok {
			switch delim {
			case '{':
				keys := map[string]bool{}
				for d.More() {
					key, err := d.Token()
					if err != nil {
						return err
					}
					s, ok := key.(string)
					if !ok || keys[s] {
						return errors.New("duplicate or invalid catalog key")
					}
					keys[s] = true
					if err := value(depth + 1); err != nil {
						return err
					}
				}
			case '[':
				for d.More() {
					if err := value(depth + 1); err != nil {
						return err
					}
				}
			default:
				return errors.New("unexpected catalog delimiter")
			}
			_, err = d.Token()
		}
		return err
	}
	if err := value(0); err != nil {
		return err
	}
	if _, err := d.Token(); err != io.EOF {
		return errors.New("trailing catalog JSON")
	}
	return nil
}

func resolve(base, ref string) string {
	u, err := url.Parse(ref)
	if err != nil || ref == "" {
		return ""
	}
	b, err := url.Parse(base)
	if err != nil {
		return ""
	}
	u = b.ResolveReference(u)
	u.Fragment = ""
	valid, err := fetch.ParseURL(u.String())
	if err != nil {
		return ""
	}
	return valid.String()
}

func add(page *Page, root Root, capture fetch.Capture, mission, id, title, landing, distribution, license string) {
	title = strings.TrimSpace(title)
	if id == "" || title == "" || len([]rune(title)) > 500 {
		return
	}
	landing = resolve(capture.SourceURL, landing)
	if landing == "" {
		landing = capture.SourceURL
	}
	var dist *string
	if distribution != "" {
		value := resolve(capture.SourceURL, distribution)
		if value == "" {
			return
		}
		dist = &value
	}
	countries := append([]string{}, root.Countries...)
	distributionKey := ""
	if dist != nil {
		distributionKey = *dist
	}
	identity := candidateID(mission, root.URL, id, landing, distributionKey)
	if root.parserVersion != "catalog-parser-v1" {
		catalogKey := root.URL
		if root.Family == "ckan" {
			u, _ := url.Parse(root.URL)
			query := u.Query()
			for _, name := range []string{"q", "rows", "start", "sort"} {
				query.Del(name)
			}
			u.RawQuery = query.Encode()
			catalogKey = u.String()
		}
		// Search query, pagination and fallback landing pages are observations,
		// not dataset identity. A repeated query hit keeps one candidate ID.
		identity = candidateID("source-candidate-v2", mission, root.Family, catalogKey, id, distributionKey)
	}
	page.Candidates = append(page.Candidates, Candidate{
		SchemaVersion: "1.0", CandidateID: identity,
		MissionID: mission, Publisher: root.Publisher, Title: title, CatalogURL: root.URL,
		LandingURL: landing, DistributionURL: dist, Countries: countries, Granularity: "unknown",
		DiscoveredAt: capture.CapturedAt, MetadataHash: capture.Artifact.SHA256, PolicyStatus: "unknown",
		Extensions: map[string]any{"acquisition.dataset_id": id, "acquisition.family": root.Family,
			"acquisition.metadata_ref": capture.Artifact.Ref(), "acquisition.metadata_url": capture.SourceURL,
			"acquisition.declared_license": license},
	})
}

func link(page *Page, capture fetch.Capture, ref, family, relation string) {
	if u := resolve(capture.SourceURL, ref); u != "" {
		page.Links = append(page.Links, Link{URL: u, Family: family, Relation: relation})
	}
}

func Parse(root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	return ParseVersion(ParserVersion, root, capture, data, mission)
}

func ParseVersion(version string, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	page := Page{Candidates: []Candidate{}, Links: []Link{}}
	if !SupportedParser(version) {
		return page, errors.New("unsupported catalog parser version")
	}
	root.parserVersion = version
	// Preserve the seed/redirect chain in the enclosing capture/entry while
	// candidate provenance names the effective catalog that supplied the bytes.
	if (version == "catalog-parser-v4" || version == ParserVersion) && root.Family == "ckan" {
		root.URL = capture.SourceURL
	}
	hash := sha256.Sum256(data)
	if hex.EncodeToString(hash[:]) != capture.Artifact.SHA256 || int64(len(data)) != capture.Artifact.ByteCount {
		return page, errors.New("catalog bytes do not match captured artifact")
	}
	if root.Family != "dcat-rdf" {
		if err := preflight(data); err != nil {
			return page, err
		}
	} else if version != "catalog-parser-v3" && version != "catalog-parser-v4" && version != ParserVersion {
		return page, errors.New("RDF/XML requires catalog parser v3")
	}
	var err error
	switch root.Family {
	case StrathconaFamily:
		page, err = parseStrathcona(page, root, capture, data, mission)
	case BramptonFamily:
		page, err = parseBrampton(page, root, capture, data, mission)
	case YorkFamily:
		page, err = parseYork(page, root, capture, data, mission)
	case "ckan":
		page, err = parseCKAN(page, root, capture, data, mission)
	case "stac":
		page, err = parseSTAC(page, root, capture, data, mission)
	case "dcat-us":
		page, err = parseDCAT(page, root, capture, data, mission)
	case "dcat-rdf":
		page, err = parseDCATRDF(page, root, capture, data, mission)
	default:
		return page, errors.New("unsupported catalog family")
	}
	if err != nil {
		return Page{}, err
	}
	if len(page.Candidates) > 1000 || len(page.Links) > 1000 {
		return Page{}, errors.New("catalog page exceeds candidate/link capacity")
	}
	seen := map[string]bool{}
	unique := make([]Candidate, 0, len(page.Candidates))
	for _, c := range page.Candidates {
		if !seen[c.CandidateID] {
			seen[c.CandidateID] = true
			unique = append(unique, c)
		}
	}
	page.Candidates = unique
	return page, nil
}

func parseCKAN(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	var wire struct {
		Success bool `json:"success"`
		Result  struct {
			Count   int64 `json:"count"`
			Results []struct {
				ID           string `json:"id"`
				Name         string `json:"name"`
				Title        string `json:"title"`
				URL          string `json:"url"`
				Private      bool   `json:"private"`
				State        string `json:"state"`
				License      string `json:"license_id"`
				Organization struct {
					Title       string `json:"title"`
					Description string `json:"description"`
				} `json:"organization"`
				Resources []struct {
					ID     string `json:"id"`
					URL    string `json:"url"`
					Name   string `json:"name"`
					Format string `json:"format"`
				} `json:"resources"`
			} `json:"results"`
		} `json:"result"`
	}
	if err := json.Unmarshal(data, &wire); err != nil {
		return page, err
	}
	if !wire.Success || wire.Result.Count < 0 || wire.Result.Results == nil {
		return page, errors.New("CKAN unsuccessful or malformed package_search response")
	}
	for index, dataset := range wire.Result.Results {
		if dataset.Private || (dataset.State != "" && dataset.State != "active") {
			continue
		}
		datasetRoot := root
		if title := strings.TrimSpace(dataset.Organization.Title); title != "" && len([]rune(title)) <= 300 {
			datasetRoot.Publisher = title
		}
		if root.parserVersion == "catalog-parser-v4" || root.parserVersion == ParserVersion {
			for _, portal := range publisherPortals(dataset.Organization.Description) {
				page.Links = append(page.Links, Link{URL: portal, Family: "publisher", Relation: "publisher_portal", Publisher: datasetRoot.Publisher, EvidencePointer: fmt.Sprintf("/result/results/%d/organization/description", index)})
			}
		}
		landing := dataset.URL
		if landing == "" {
			// API URL paths vary by provider; retain the captured package search as
			// provenance rather than inventing a provider-specific landing route.
			landing = capture.SourceURL
		}
		for _, resource := range dataset.Resources {
			if resource.URL != "" {
				before := len(page.Candidates)
				add(&page, datasetRoot, capture, mission, dataset.ID, dataset.Title, landing, resource.URL, dataset.License)
				if root.parserVersion != "catalog-parser-v1" && len(page.Candidates) > before {
					ext := page.Candidates[len(page.Candidates)-1].Extensions
					ext["acquisition.distribution_title"] = resource.Name
					ext["acquisition.distribution_format"] = resource.Format
				}
			}
		}
		if len(dataset.Resources) == 0 {
			add(&page, datasetRoot, capture, mission, dataset.ID, dataset.Title, landing, "", dataset.License)
		}
	}
	u, _ := url.Parse(capture.SourceURL)
	q := u.Query()
	start, err := strconv.ParseInt(q.Get("start"), 10, 64)
	if q.Get("start") == "" {
		start, err = 0, nil
	}
	rows, rowErr := strconv.ParseInt(q.Get("rows"), 10, 32)
	if err != nil || rowErr != nil || start < 0 || rows < 1 || rows > 100 || len(wire.Result.Results) > int(rows) {
		return Page{}, errors.New("invalid CKAN bounded pagination")
	}
	if len(wire.Result.Results) > 0 && int64(len(wire.Result.Results)) < wire.Result.Count-start {
		q.Set("start", strconv.FormatInt(start+int64(len(wire.Result.Results)), 10))
		u.RawQuery = q.Encode()
		link(&page, capture, u.String(), "ckan", "next")
	}
	if root.parserVersion != "catalog-parser-v1" && wire.Result.Count == 0 {
		if refined := refineQuery(q.Get("q")); refined != "" {
			q.Set("q", refined)
			q.Set("start", "0")
			u.RawQuery = q.Encode()
			link(&page, capture, u.String(), "ckan", "query_refinement")
		}
	}
	return page, nil
}

// Publisher descriptions often contain the source portal link in harvested
// catalogs. Preserve only explicit public origin links; protocol inference and
// network admission remain the planner/access profile's responsibility.
var portalPattern = regexp.MustCompile(`https?://[^\s<>"\[\]()]+`)

func publisherPortals(description string) []string {
	result := []string{}
	seen := map[string]bool{}
	if len(description) > 65536 {
		return result
	}
	for _, raw := range portalPattern.FindAllString(description, 8) {
		u, err := fetch.ParseURL(raw)
		if err != nil || u.Path != "" && u.Path != "/" || u.RawQuery != "" {
			continue
		}
		u.Path = ""
		if !seen[u.String()] {
			seen[u.String()] = true
			result = append(result, u.String())
		}
	}
	return result
}

var queryTokens = regexp.MustCompile(`[A-Za-z]+`)

func refineQuery(query string) string {
	tokens := queryTokens.FindAllString(strings.ToLower(query), -1)
	if len(tokens) < 2 {
		return ""
	}
	// Some CKAN providers do not support phrase/Boolean query syntax. A
	// zero-result probe broadens to an observed entity-source term once.
	for _, preferred := range []string{"directory", "contractors", "contractor", "registry", "register", "establishments", "licences", "licenses"} {
		for _, token := range tokens {
			if token == preferred {
				return token
			}
		}
	}
	return ""
}

func parseSTAC(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	var wire struct {
		Version     string `json:"stac_version"`
		Type        string `json:"type"`
		ID          string `json:"id"`
		Title       string `json:"title"`
		Description string `json:"description"`
		License     string `json:"license"`
		Links       []struct {
			Href   string `json:"href"`
			Rel    string `json:"rel"`
			Method string `json:"method"`
			Latest bool   `json:"latest"`
		} `json:"links"`
		Assets map[string]struct {
			Href  string `json:"href"`
			Title string `json:"title"`
		} `json:"assets"`
	}
	if err := json.Unmarshal(data, &wire); err != nil {
		return page, err
	}
	if wire.Version == "" || wire.ID == "" || (wire.Type != "Catalog" && wire.Type != "Collection" && wire.Type != "Feature") {
		return page, errors.New("malformed STAC catalog/collection/item")
	}
	title := wire.Title
	if title == "" {
		title = wire.ID
	}
	// Map iteration order must not change replay outputs.
	keys := sortedKeys(wire.Assets)
	for _, key := range keys {
		asset := wire.Assets[key]
		add(&page, root, capture, mission, wire.ID+":"+key, title, capture.SourceURL, asset.Href, wire.License)
	}
	// Freeze one advertised latest edge from this capture. Overture marks a
	// child link latest=true; other STAC providers use rel=latest.
	latest := ""
	for _, l := range wire.Links {
		if l.Rel == "latest" || l.Rel == "child" && l.Latest {
			if l.Method != "" && l.Method != "GET" {
				return page, errors.New("latest STAC link requires unsupported method")
			}
			resolved := resolve(capture.SourceURL, l.Href)
			if resolved == "" || latest != "" && latest != resolved {
				return page, errors.New("invalid or conflicting latest STAC links")
			}
			latest = resolved
		}
	}
	for _, l := range wire.Links {
		if l.Method != "" && l.Method != "GET" {
			continue
		}
		switch l.Rel {
		case "child", "item", "collection", "next", "latest":
			if latest != "" && (l.Rel == "child" || l.Rel == "latest") && resolve(capture.SourceURL, l.Href) != latest {
				continue
			}
			link(&page, capture, l.Href, "stac", l.Rel)
		}
	}
	return page, nil
}

func parseDCAT(page Page, root Root, capture fetch.Capture, data []byte, mission string) (Page, error) {
	var wire struct {
		Dataset []struct {
			ID           string `json:"identifier"`
			Title        string `json:"title"`
			Landing      string `json:"landingPage"`
			License      string `json:"license"`
			Distribution []struct {
				Download string `json:"downloadURL"`
				Access   string `json:"accessURL"`
			} `json:"distribution"`
		} `json:"dataset"`
	}
	if err := json.Unmarshal(data, &wire); err != nil {
		return page, err
	}
	if wire.Dataset == nil {
		return page, errors.New("missing DCAT-US dataset array")
	}
	for _, dataset := range wire.Dataset {
		if len(dataset.Distribution) == 0 {
			add(&page, root, capture, mission, dataset.ID, dataset.Title, dataset.Landing, "", dataset.License)
		}
		for _, distribution := range dataset.Distribution {
			landing := dataset.Landing
			if landing == "" {
				landing = distribution.Access
			}
			// accessURL is a landing page, not a downloadURL.
			add(&page, root, capture, mission, dataset.ID, dataset.Title, landing, distribution.Download, dataset.License)
		}
	}
	return page, nil
}

// SupportedFamily is shared by source validation and durable frontier replay.
func SupportedFamily(family string) bool {
	switch family {
	case "ckan", "stac", "dcat-us", "dcat-rdf", YorkFamily, BramptonFamily, StrathconaFamily:
		return true
	default:
		return false
	}
}

func ValidateRoot(r Root) error {
	if _, err := fetch.ParseURL(r.URL); err != nil {
		return err
	}
	if r.Publisher == "" || len([]rune(r.Publisher)) > 300 {
		return errors.New("invalid publisher")
	}
	if !SupportedFamily(r.Family) {
		return errors.New("unsupported catalog family")
	}
	if r.Family == YorkFamily && (r.URL != YorkItem || r.Publisher != YorkPublisher || len(r.Countries) != 1 || r.Countries[0] != "CA") {
		return errors.New("unreviewed York catalog root")
	}
	if r.Family == StrathconaFamily && (r.URL != StrathconaItem || r.Publisher != StrathconaPublisher || len(r.Countries) != 1 || r.Countries[0] != "CA") {
		return errors.New("unreviewed Strathcona catalog root")
	}
	if r.Family == BramptonFamily && (r.URL != BramptonItem || r.Publisher != BramptonPublisher || len(r.Countries) != 1 || r.Countries[0] != "CA") {
		return errors.New("unreviewed Brampton catalog root")
	}
	if len(r.QueryTerms) > 8 || len(r.QueryTerms) > 0 && r.Family != "ckan" {
		return errors.New("invalid catalog query family")
	}
	for _, term := range r.QueryTerms {
		if strings.TrimSpace(term) == "" || len(term) > 300 {
			return errors.New("invalid catalog query term")
		}
	}
	for _, country := range r.Countries {
		if len(country) != 2 || country[0] < 'A' || country[0] > 'Z' || country[1] < 'A' || country[1] > 'Z' {
			return fmt.Errorf("invalid country %q", country)
		}
	}
	return nil
}

// StartURLs expands trusted query families, never dataset IDs or URLs generated
// by a model. The source root remains unchanged for provenance/deduplication.
func (r Root) StartURLs() []string {
	if len(r.QueryTerms) == 0 {
		return []string{r.URL}
	}
	urls := make([]string, 0, len(r.QueryTerms))
	for _, term := range r.QueryTerms {
		u, _ := url.Parse(r.URL)
		query := u.Query()
		query.Set("q", term)
		query.Set("start", "0")
		if query.Get("rows") == "" {
			query.Set("rows", "5")
		}
		u.RawQuery = query.Encode()
		urls = append(urls, u.String())
	}
	return urls
}
