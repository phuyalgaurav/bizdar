package fetch

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"reflect"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

const searchBodyLimit = int64(2 << 20)

// ReplaySearchReport performs no transport or ledger operation. Cache admission
// must separately verify the retained reservation and freshness in SQL.
func ReplaySearchReport(expectedInputRef string, saved SearchReport, store *platform.ArtifactStore) (SearchReport, error) {
	if !strings.HasPrefix(expectedInputRef, "urn:sha256:") || saved.InputRef != expectedInputRef ||
		saved.Version != "local-business-search-run-v1" || saved.Status != "captured" || saved.CapturedAt.IsZero() ||
		saved.ReservationID == "" || saved.UpstreamWireBytesKnown {
		return SearchReport{}, errors.New("incompatible search replay manifest")
	}
	inputBytes, err := store.Read(strings.TrimPrefix(saved.InputRef, "urn:sha256:"), 1<<20)
	if err != nil {
		return SearchReport{}, err
	}
	var input SearchInput
	decoder := json.NewDecoder(bytes.NewReader(inputBytes))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&input); err != nil {
		return SearchReport{}, err
	}
	if decoder.Decode(new(any)) != io.EOF {
		return SearchReport{}, errors.New("search replay input has trailing data")
	}
	if err := input.Validate(); err != nil {
		return SearchReport{}, err
	}
	if saved.ConservativeRequests != int64(len(input.Engines)) || saved.ConservativeBytes != int64(len(input.Engines))*(8<<20)+searchBodyLimit {
		return SearchReport{}, errors.New("search replay allowance differs from its request")
	}
	body, err := store.Read(saved.Artifact.SHA256, searchBodyLimit)
	if err != nil || int64(len(body)) != saved.Artifact.ByteCount {
		return SearchReport{}, errors.New("search replay body unavailable or size differs")
	}
	candidates, unavailable, err := parseSearchBody(body, len(input.Engines))
	if err != nil {
		return SearchReport{}, err
	}
	if !reflect.DeepEqual(saved.Candidates, candidates) || !reflect.DeepEqual(saved.UnresponsiveEngines, unavailable) {
		return SearchReport{}, errors.New("search replay output differs from captured bytes")
	}
	return saved, nil
}

type SearchInput struct {
	Version string   `json:"version"`
	Origin  string   `json:"origin"`
	Query   string   `json:"query"`
	Engines []string `json:"engines"`
}

func (s SearchInput) Validate() error {
	u, err := url.Parse(s.Origin)
	if err != nil || u.Scheme != "http" || (u.Hostname() != "127.0.0.1" && u.Hostname() != "::1") ||
		u.User != nil || u.Path != "" || u.RawQuery != "" || u.Fragment != "" ||
		s.Version != "local-business-search-v1" || strings.TrimSpace(s.Query) == "" ||
		utf8.RuneCountInString(s.Query) > 512 || strings.ContainsAny(s.Query, "\r\n\x00") ||
		len(s.Engines) == 0 || len(s.Engines) > 2 {
		return errors.New("invalid fixed-loopback search request")
	}
	seen := map[string]bool{}
	for _, engine := range s.Engines {
		if (engine != "brave" && engine != "duckduckgo") || seen[engine] {
			return errors.New("unsupported or duplicate search engine")
		}
		seen[engine] = true
	}
	return nil
}

type SearchCandidate struct {
	URL   string `json:"url"`
	Title string `json:"title"`
}

type SearchReport struct {
	Status                 string            `json:"status"`
	Version                string            `json:"version"`
	InputRef               string            `json:"input_ref"`
	ReservationID          string            `json:"reservation_id"`
	Artifact               platform.Artifact `json:"artifact"`
	CapturedAt             time.Time         `json:"captured_at"`
	Candidates             []SearchCandidate `json:"candidates"`
	UnresponsiveEngines    []any             `json:"unresponsive_engines"`
	ConservativeRequests   int64             `json:"conservative_requests"`
	ConservativeBytes      int64             `json:"conservative_bytes"`
	UpstreamWireBytesKnown bool              `json:"upstream_wire_bytes_known"`
}

// SearchLocal reserves one shared slot per explicitly selected engine. Captured
// snippets remain candidate discovery only; they cannot verify identity or need.
func SearchLocal(ctx context.Context, input SearchInput, budget string, ledger Ledger,
	store *platform.ArtifactStore, admission *SharedAdmission) (SearchReport, error) {
	return searchLocal(ctx, input, budget, ledger, store, admission, nil)
}

func searchLocal(ctx context.Context, input SearchInput, budget string, ledger Ledger,
	store *platform.ArtifactStore, admission *SharedAdmission, transport http.RoundTripper) (result SearchReport, err error) {
	if err := input.Validate(); err != nil {
		return result, err
	}
	if ledger == nil || store == nil || admission == nil || budget == "" {
		return result, errors.New("search requires shared admission, storage and SQL budget")
	}
	if err := store.CheckCapacity(searchBodyLimit); err != nil {
		return result, err
	}
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	// Use a fixed acquisition order across processes, avoiding nested host-lock
	// deadlocks for requests supplying the same engines in a different order.
	selected := map[string]bool{}
	for _, engine := range input.Engines {
		selected[engine] = true
	}
	leases := []*SharedLease{}
	defer func() {
		for i := len(leases) - 1; i >= 0; i-- {
			err = errors.Join(err, leases[i].Release())
		}
	}()
	for _, engine := range []string{"brave", "duckduckgo"} {
		if !selected[engine] {
			continue
		}
		host := "search.brave.com"
		if engine == "duckduckgo" {
			host = "duckduckgo.com"
		}
		lease, acquireErr := admission.Acquire(ctx, host)
		if acquireErr != nil {
			return result, acquireErr
		}
		leases = append(leases, lease)
	}
	if err := store.CheckCapacity(searchBodyLimit); err != nil {
		return result, err
	}
	requests := int64(len(input.Engines))
	// SearXNG does not return its per-engine wire byte counts. Keep the full
	// conservative allowance; local JSON size is not substituted for upstream I/O.
	allowance := requests*(8<<20) + searchBodyLimit
	id := uuid()
	if err := ledger.Reserve(ctx, platform.BudgetReservation{
		SchemaVersion: "1.0", ReservationID: id, BudgetID: budget, RequestAllowance: requests,
		ByteAllowance: allowance, Accounting: "conservative",
		Extensions: map[string]any{"acquisition.kind": "metasearch", "acquisition.engines": input.Engines,
			"acquisition.upstream_wire_bytes_known": false},
	}); err != nil {
		return result, fmt.Errorf("search budget admission: %w", err)
	}
	result.ReservationID = id
	query := url.Values{"q": {input.Query}, "format": {"json"}, "engines": {strings.Join(input.Engines, ",")},
		"language": {"en"}, "pageno": {"1"}}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, input.Origin+"/search?"+query.Encode(), nil)
	if err != nil {
		return result, err
	}
	if transport == nil {
		t := &http.Transport{Proxy: nil, DisableCompression: true, MaxConnsPerHost: 1, ResponseHeaderTimeout: 15 * time.Second}
		defer t.CloseIdleConnections()
		transport = t
	}
	client := &http.Client{Transport: transport, Timeout: 20 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	for _, lease := range leases {
		lease.markDispatched()
	}
	response, err := client.Do(req)
	if err != nil {
		return result, errors.New("local search transport unavailable; allowance retained")
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, searchBodyLimit+1))
	if err != nil || int64(len(body)) > searchBodyLimit {
		return result, errors.New("search response incomplete or exceeds body limit; allowance retained")
	}
	// Full local consumption does not establish completion/spacing for upstream
	// engines: keep the conservative shared deadline through Release.
	if response.StatusCode != http.StatusOK {
		return result, fmt.Errorf("local search HTTP status %d", response.StatusCode)
	}
	candidates, unresponsive, err := parseSearchBody(body, len(input.Engines))
	if err != nil {
		return result, err
	}
	artifact, err := store.Put(bytes.NewReader(body), searchBodyLimit)
	if err != nil {
		return result, err
	}
	result = SearchReport{Status: "captured", Version: "local-business-search-run-v1", ReservationID: id, Artifact: artifact,
		CapturedAt: time.Now().UTC(), Candidates: candidates, UnresponsiveEngines: unresponsive,
		ConservativeRequests: requests, ConservativeBytes: allowance, UpstreamWireBytesKnown: false}
	if err := ledger.Settle(ctx, id, requests, allowance); err != nil {
		return result, fmt.Errorf("%w: %w", ErrBudgetSettlement, err)
	}
	return result, nil
}

// parseSearchBody is shared by live capture and immutable offline replay.
func parseSearchBody(body []byte, engines int) ([]SearchCandidate, []any, error) {
	var parsed struct {
		Results []struct {
			URL   string `json:"url"`
			Title string `json:"title"`
		} `json:"results"`
		UnresponsiveEngines []any `json:"unresponsive_engines"`
	}
	if err := json.Unmarshal(body, &parsed); err != nil {
		return nil, nil, errors.New("invalid search JSON")
	}
	if parsed.Results == nil || (len(parsed.Results) == 0 && len(parsed.UnresponsiveEngines) >= engines) {
		return nil, nil, errors.New("search result envelope or selected engines unavailable")
	}
	if len(parsed.Results) > 1000 || len(parsed.UnresponsiveEngines) > 20 {
		return nil, nil, errors.New("search result count exceeds bound")
	}
	candidates := []SearchCandidate{}
	seen := map[string]bool{}
	for _, candidate := range parsed.Results {
		u, err := ParseURL(candidate.URL)
		if err != nil || seen[u.String()] {
			continue
		}
		seen[u.String()] = true
		title := []rune(candidate.Title)
		if len(title) > 500 {
			title = title[:500]
		}
		candidates = append(candidates, SearchCandidate{URL: u.String(), Title: string(title)})
		if len(candidates) == 10 {
			break
		}
	}
	return candidates, parsed.UnresponsiveEngines, nil
}
