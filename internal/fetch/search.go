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
const boundedSearchBodyLimit = int64(512 << 10)
const boundedSearchProfile = "bounded-search-response-v1"
const boundedSearchVersion = "local-business-search-run-v2"

func probeSearchProfile(ctx context.Context, client *http.Client, origin string) error {
	probe, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(probe, http.MethodGet, origin+"/bizdar/search-profile", nil)
	if err != nil {
		return err
	}
	response, err := client.Do(req)
	if err != nil {
		return errors.New("bounded search profile unavailable")
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, 4097))
	if err != nil || len(body) > 4096 || response.StatusCode != http.StatusOK {
		return errors.New("bounded search profile unavailable")
	}
	var profile struct {
		Profile  string `json:"profile"`
		Body     int64  `json:"body_limit"`
		Header   int64  `json:"header_limit"`
		Local    int64  `json:"local_limit"`
		Requests int    `json:"engine_requests"`
	}
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&profile) != nil || decoder.Decode(new(any)) != io.EOF || profile.Profile != boundedSearchProfile ||
		profile.Body != 2<<20 || profile.Header != 64<<10 || profile.Local != boundedSearchBodyLimit || profile.Requests != 1 {
		return errors.New("bounded search profile differs; no engine query dispatched")
	}
	return nil
}

func searchAllowance(version string, engines int64) (int64, int64, error) {
	if version == ExaSearchVersion && engines == 1 {
		return exaAllowance, searchBodyLimit, nil
	}
	if version == "local-business-search-run-v1" {
		return engines*(8<<20) + searchBodyLimit, searchBodyLimit, nil
	}
	if version == boundedSearchVersion {
		// Each engine has a 2 MiB raw/decoded body cap, a 64 KiB header
		// cap, no subrequests/retries/redirects, and conservative spare room.
		// Local oversize detection reads at most one additional byte.
		return engines*(3<<20) + boundedSearchBodyLimit + 1, boundedSearchBodyLimit, nil
	}
	return 0, 0, errors.New("unsupported search capture version")
}

func validateSearchProfile(body []byte, version string) error {
	if version != boundedSearchVersion {
		return nil
	}
	var envelope struct {
		Profile string `json:"_bizdar_search_profile"`
	}
	if json.Unmarshal(body, &envelope) != nil || envelope.Profile != boundedSearchProfile {
		return errors.New("bounded search response profile is unavailable or differs")
	}
	return nil
}

// ReplaySearchReport performs no transport or ledger operation. Cache admission
// must separately verify the retained reservation and freshness in SQL.
func ReplaySearchReport(expectedInputRef string, saved SearchReport, store *platform.ArtifactStore) (SearchReport, error) {
	if !strings.HasPrefix(expectedInputRef, "urn:sha256:") || saved.InputRef != expectedInputRef ||
		saved.Status != "captured" || saved.CapturedAt.IsZero() ||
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
	if (saved.Version == ExaSearchVersion) != (input.Version == ExaInputVersion) {
		return SearchReport{}, errors.New("search replay provider version differs")
	}
	if saved.Version == boundedSearchVersion && utf8.RuneCountInString(input.Query) > 499 {
		return SearchReport{}, errors.New("bounded replay query exceeds its engine length limit")
	}
	allowance, bodyLimit, err := searchAllowance(saved.Version, int64(len(input.Engines)))
	if err != nil {
		return SearchReport{}, err
	}
	if saved.ConservativeRequests != int64(len(input.Engines)) || saved.ConservativeBytes != allowance {
		return SearchReport{}, errors.New("search replay allowance differs from its request")
	}
	body, err := store.Read(saved.Artifact.SHA256, bodyLimit)
	if err != nil || int64(len(body)) != saved.Artifact.ByteCount {
		return SearchReport{}, errors.New("search replay body unavailable or size differs")
	}
	if err := validateSearchProfile(body, saved.Version); err != nil {
		return SearchReport{}, err
	}
	if saved.Version == ExaSearchVersion {
		if err := replayExa(saved, input, body); err != nil {
			return SearchReport{}, err
		}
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
	if s.Version == ExaInputVersion {
		if s.Origin != exaOrigin || len(s.Engines) != 1 || s.Engines[0] != "exa" ||
			strings.TrimSpace(s.Query) == "" || utf8.RuneCountInString(s.Query) > 499 ||
			strings.ContainsAny(s.Query, "\r\n\x00") {
			return errors.New("invalid fixed anonymous MCP request")
		}
		return nil
	}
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
	if input.Version == ExaInputVersion {
		return searchExa(ctx, input, budget, ledger, store, admission, nil)
	}
	return searchLocal(ctx, input, budget, ledger, store, admission, nil)
}

func searchLocal(ctx context.Context, input SearchInput, budget string, ledger Ledger,
	store *platform.ArtifactStore, admission *SharedAdmission, transport http.RoundTripper) (result SearchReport, err error) {
	if err := input.Validate(); err != nil {
		return result, err
	}
	if utf8.RuneCountInString(input.Query) > 499 {
		return result, errors.New("bounded search query exceeds both selected engines' supported length")
	}
	if ledger == nil || store == nil || admission == nil || budget == "" {
		return result, errors.New("search requires shared admission, storage and SQL budget")
	}
	if err := store.CheckCapacity(boundedSearchBodyLimit); err != nil {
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
	if err := store.CheckCapacity(boundedSearchBodyLimit); err != nil {
		return result, err
	}
	if transport == nil {
		t := &http.Transport{Proxy: nil, DisableCompression: true, MaxConnsPerHost: 1, ResponseHeaderTimeout: 15 * time.Second}
		defer t.CloseIdleConnections()
		transport = t
	}
	client := &http.Client{Transport: transport, Timeout: 20 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	// This loopback metadata check has no upstream transport. An older image
	// must not consume a reservation merely because the guarded route is absent.
	if err := probeSearchProfile(ctx, client, input.Origin); err != nil {
		return result, err
	}
	requests := int64(len(input.Engines))
	// SearXNG does not return its per-engine wire byte counts. Keep the full
	// conservative allowance; local JSON size is not substituted for upstream I/O.
	allowance, _, _ := searchAllowance(boundedSearchVersion, requests)
	id := uuid()
	if err := ledger.Reserve(ctx, platform.BudgetReservation{
		SchemaVersion: "1.0", ReservationID: id, BudgetID: budget, RequestAllowance: requests,
		ByteAllowance: allowance, Accounting: "conservative",
		Extensions: map[string]any{"acquisition.kind": "metasearch", "acquisition.engines": input.Engines,
			"acquisition.upstream_wire_bytes_known": false, "acquisition.search_profile": boundedSearchProfile},
	}); err != nil {
		return result, fmt.Errorf("search budget admission: %w", err)
	}
	result.ReservationID = id
	query := url.Values{"q": {input.Query}, "format": {"json"}, "engines": {strings.Join(input.Engines, ",")},
		"language": {"en"}, "pageno": {"1"}}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, input.Origin+"/bizdar/search/v2?"+query.Encode(), nil)
	if err != nil {
		return result, err
	}
	for _, lease := range leases {
		lease.markDispatched()
	}
	response, err := client.Do(req)
	if err != nil {
		return result, errors.New("local search transport unavailable; allowance retained")
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, boundedSearchBodyLimit+1))
	if err != nil || int64(len(body)) > boundedSearchBodyLimit {
		return result, errors.New("search response incomplete or exceeds body limit; allowance retained")
	}
	// Full local consumption does not establish completion/spacing for upstream
	// engines: keep the conservative shared deadline through Release.
	if response.StatusCode != http.StatusOK {
		return result, fmt.Errorf("local search HTTP status %d", response.StatusCode)
	}
	if response.Header.Get("X-Bizdar-Search-Profile") != boundedSearchProfile {
		return result, errors.New("bounded search endpoint profile differs")
	}
	if err := validateSearchProfile(body, boundedSearchVersion); err != nil {
		return result, err
	}
	// SearXNG workers have separate suspension state. Persist protection errors
	// in the shared host ledger before parsing results, including an all-down
	// response. A later process must defer before funding or provider dispatch.
	if err := backoffSearchFailures(body, leases, time.Now()); err != nil {
		return result, err
	}
	candidates, unresponsive, err := parseSearchBody(body, len(input.Engines))
	if err != nil {
		return result, err
	}
	artifact, err := store.Put(bytes.NewReader(body), boundedSearchBodyLimit)
	if err != nil {
		return result, err
	}
	result = SearchReport{Status: "captured", Version: boundedSearchVersion, ReservationID: id, Artifact: artifact,
		CapturedAt: time.Now().UTC(), Candidates: candidates, UnresponsiveEngines: unresponsive,
		ConservativeRequests: requests, ConservativeBytes: allowance, UpstreamWireBytesKnown: false}
	if err := ledger.Settle(ctx, id, requests, allowance); err != nil {
		return result, fmt.Errorf("%w: %w", ErrBudgetSettlement, err)
	}
	return result, nil
}

func searchFailureCooldown(reason string) time.Duration {
	reason = strings.ToLower(reason)
	switch {
	case strings.Contains(reason, "recaptcha"):
		return 7 * 24 * time.Hour
	case strings.Contains(reason, "cloudflare") && strings.Contains(reason, "captcha"):
		return 15 * 24 * time.Hour
	case strings.Contains(reason, "captcha"):
		return time.Hour
	case strings.Contains(reason, "too many request"), strings.Contains(reason, "429"):
		return 15 * time.Minute
	case strings.Contains(reason, "access denied"), strings.Contains(reason, "403"):
		return 24 * time.Hour
	case strings.HasPrefix(reason, "suspended:"):
		return 5 * time.Minute
	default:
		return 0
	}
}

func backoffSearchFailures(body []byte, leases []*SharedLease, now time.Time) error {
	var envelope struct {
		Failures []json.RawMessage `json:"unresponsive_engines"`
	}
	if json.Unmarshal(body, &envelope) != nil || len(envelope.Failures) > 20 {
		return nil // The ordinary parser rejects invalid/oversized envelopes.
	}
	for _, raw := range envelope.Failures {
		var failure []string
		if json.Unmarshal(raw, &failure) != nil || len(failure) != 2 || len(failure[1]) > 512 {
			continue
		}
		delay := searchFailureCooldown(failure[1])
		if delay == 0 {
			continue
		}
		host := map[string]string{"brave": "search.brave.com", "duckduckgo": "duckduckgo.com"}[failure[0]]
		for _, lease := range leases {
			if lease.host == host {
				if err := lease.Backoff(now.Add(delay)); err != nil {
					return fmt.Errorf("search provider cooldown persistence: %w", err)
				}
			}
		}
	}
	return nil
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
