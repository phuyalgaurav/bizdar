package fetch

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func boundedResponse(status int, body string, headers http.Header) *http.Response {
	if headers == nil {
		headers = http.Header{}
	}
	headers.Set("X-Bizdar-Search-Profile", boundedSearchProfile)
	var value map[string]any
	if json.Unmarshal([]byte(body), &value) == nil && value != nil {
		value["_bizdar_search_profile"] = boundedSearchProfile
		encoded, _ := json.Marshal(value)
		body = string(encoded)
	}
	return response(status, body, headers)
}

func profileResponse() *http.Response {
	return response(200, `{"profile":"bounded-search-response-v1","body_limit":2097152,"header_limit":65536,"local_limit":524288,"engine_requests":1}`, http.Header{"Content-Type": []string{"application/json"}})
}

func searchFixture(t *testing.T) (SearchInput, *fakeLedger, *platform.ArtifactStore, *SharedAdmission) {
	t.Helper()
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { store.Close() })
	admission, _ := sharedFixture(t, 8)
	return SearchInput{Version: "local-business-search-v1", Origin: "http://127.0.0.1:8888",
			Query: "Synthetic Plumbing Canada", Engines: []string{"brave", "duckduckgo"}},
		&fakeLedger{settlements: map[string][2]int64{}}, store, admission
}

func TestSearchConservativeFanoutAndCandidateOnlyOutput(t *testing.T) {
	input, ledger, store, admission := searchFixture(t)
	calls := 0
	transport := roundTrip(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path == "/bizdar/search-profile" {
			return profileResponse(), nil
		}
		calls++
		if r.URL.Host != "127.0.0.1:8888" || r.URL.Path != "/bizdar/search/v2" || r.URL.Query().Get("engines") != "brave,duckduckgo" {
			t.Fatal("search escaped fixed origin/engines")
		}
		return boundedResponse(200, `{"results":[{"url":"https://example.com/","title":"Candidate"},{"url":"http://127.0.0.1/private","title":"Unsafe"},{"url":"https://example.com/","title":"Duplicate"}],"unresponsive_engines":[["duckduckgo","CAPTCHA"]]}`, nil), nil
	})
	r, err := searchLocal(context.Background(), input, "test-budget", ledger, store, admission, transport)
	if err != nil {
		t.Fatal(err)
	}
	if calls != 1 || len(r.Candidates) != 1 || r.Candidates[0].URL != "https://example.com/" || r.UpstreamWireBytesKnown {
		t.Fatalf("wrong candidate/measurement semantics: %+v", r)
	}
	if len(ledger.reservations) != 1 || ledger.reservations[0].RequestAllowance != 2 {
		t.Fatal("fanout not reserved")
	}
	charged := ledger.settlements[r.ReservationID]
	expected, _, _ := searchAllowance(boundedSearchVersion, 2)
	if charged[0] != 2 || charged[1] != expected {
		t.Fatal("local JSON bytes incorrectly substituted for upstream accounting")
	}
	if _, err := store.Read(r.Artifact.SHA256, searchBodyLimit); err != nil {
		t.Fatal(err)
	}
}

func TestSearchBudgetDenialStopsDispatchAndFailureRetainsAllowance(t *testing.T) {
	for _, mode := range []string{"denied", "transport", "redirect", "oversized", "bad-json", "engines-down", "missing-envelope", "missing-profile-header", "missing-profile-body"} {
		t.Run(mode, func(t *testing.T) {
			input, ledger, store, admission := searchFixture(t)
			ledger.deny = mode == "denied"
			calls := 0
			transport := roundTrip(func(r *http.Request) (*http.Response, error) {
				if r.URL.Path == "/bizdar/search-profile" {
					return profileResponse(), nil
				}
				calls++
				switch mode {
				case "missing-profile-header":
					r := boundedResponse(200, `{"results":[],"unresponsive_engines":[]}`, nil)
					r.Header.Del("X-Bizdar-Search-Profile")
					return r, nil
				case "missing-profile-body":
					return response(200, `{"results":[],"unresponsive_engines":[]}`, http.Header{"X-Bizdar-Search-Profile": []string{boundedSearchProfile}}), nil
				case "transport":
					return nil, errors.New("synthetic interruption")
				case "redirect":
					return response(302, "", http.Header{"Location": []string{"https://external.invalid/"}}), nil
				case "oversized":
					return response(200, strings.Repeat("x", int(searchBodyLimit)+1), nil), nil
				case "engines-down":
					return boundedResponse(200, `{"results":[],"unresponsive_engines":[["brave","error"],["duckduckgo","CAPTCHA"]]}`, nil), nil
				case "missing-envelope":
					return response(200, `{}`, nil), nil
				default:
					return response(200, "not JSON", nil), nil
				}
			})
			if _, err := searchLocal(context.Background(), input, "test-budget", ledger, store, admission, transport); err == nil {
				t.Fatal("failure admitted")
			}
			if mode == "denied" && calls != 0 {
				t.Fatal("budget denial dispatched")
			}
			if calls > 1 || len(ledger.settlements) != 0 {
				t.Fatal("failure followed redirect or refunded uncertain fanout")
			}
		})
	}
}

func TestSearchRejectsForeignOriginsAndUnsupportedEngines(t *testing.T) {
	for _, origin := range []string{"https://example.com", "http://localhost:8888", "http://127.0.0.1:8888/path", "http://user:pass@127.0.0.1:8888"} {
		input, _, _, _ := searchFixture(t)
		input.Origin = origin
		if input.Validate() == nil {
			t.Fatalf("unsafe origin accepted: %s", origin)
		}
	}
	input, _, _, _ := searchFixture(t)
	input.Engines = []string{"unknown"}
	if input.Validate() == nil {
		t.Fatal("unbounded engine accepted")
	}
}

func TestNewBoundedSearchRejectsUnsupportedLengthBeforeReservation(t *testing.T) {
	input, ledger, store, admission := searchFixture(t)
	input.Query = strings.Repeat("x", 500)
	if err := input.Validate(); err != nil {
		t.Fatal("legacy logical input bound changed")
	}
	if _, err := searchLocal(context.Background(), input, "test-budget", ledger, store, admission, nil); err == nil {
		t.Fatal("an engine would silently skip this query")
	}
	if len(ledger.reservations) != 0 {
		t.Fatal("unsupported query reserved or dispatched")
	}
}

func TestRetainedSearchReplaysOriginalBytesWithoutDispatchOrNewAccounting(t *testing.T) {
	input, ledger, store, admission := searchFixture(t)
	calls := 0
	transport := roundTrip(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path == "/bizdar/search-profile" {
			return profileResponse(), nil
		}
		calls++
		return boundedResponse(200, `{"results":[{"url":"https://example.com/","title":"Original"}],"unresponsive_engines":[]}`, nil), nil
	})
	saved, err := searchLocal(context.Background(), input, "test-budget", ledger, store, admission, transport)
	if err != nil {
		t.Fatal(err)
	}
	encoded, _ := json.Marshal(input)
	request, err := store.Put(bytes.NewReader(encoded), 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	saved.InputRef = request.Ref()
	for i := 0; i < 2; i++ {
		replayed, err := ReplaySearchReport(request.Ref(), saved, store)
		if err != nil || replayed.CapturedAt != saved.CapturedAt || replayed.ReservationID != saved.ReservationID {
			t.Fatalf("retained observation changed: %+v %v", replayed, err)
		}
	}
	if calls != 1 || len(ledger.reservations) != 1 || len(ledger.settlements) != 1 {
		t.Fatal("replay issued transport or changed original accounting")
	}
	for _, mode := range []string{"request", "candidate", "body-size", "allowance", "wire-claim", "unavailable"} {
		t.Run(mode, func(t *testing.T) {
			changed := saved
			expected := request.Ref()
			switch mode {
			case "request":
				expected = "urn:sha256:" + strings.Repeat("b", 64)
			case "candidate":
				changed.Candidates = []SearchCandidate{{URL: "https://other.example.com/", Title: "Invented"}}
			case "body-size":
				changed.Artifact.ByteCount++
			case "allowance":
				changed.ConservativeBytes--
			case "wire-claim":
				changed.UpstreamWireBytesKnown = true
			case "unavailable":
				changed.Artifact.SHA256 = strings.Repeat("b", 64)
			}
			if _, err := ReplaySearchReport(expected, changed, store); err == nil {
				t.Fatal("altered search replay accepted")
			}
		})
	}
}

func TestMissingBoundedProfileStopsBeforeFundingAndDispatch(t *testing.T) {
	input, ledger, store, admission := searchFixture(t)
	queries := 0
	transport := roundTrip(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/bizdar/search-profile" {
			queries++
		}
		return response(404, `{}`, nil), nil
	})
	if _, err := searchLocal(context.Background(), input, "test-budget", ledger, store, admission, transport); err == nil {
		t.Fatal("old endpoint admitted")
	}
	if queries != 0 || len(ledger.reservations) != 0 {
		t.Fatal("missing profile spent allowance or dispatched engines")
	}
}

func TestLegacySearchReplayKeepsOriginalAllowance(t *testing.T) {
	input, _, store, _ := searchFixture(t)
	encoded, _ := json.Marshal(input)
	request, _ := store.Put(bytes.NewReader(encoded), 1<<20)
	body := []byte(`{"results":[{"url":"https://example.com/","title":"Legacy"}],"unresponsive_engines":[]}`)
	artifact, _ := store.Put(bytes.NewReader(body), searchBodyLimit)
	legacy := SearchReport{Status: "captured", Version: "local-business-search-run-v1", InputRef: request.Ref(), ReservationID: uuid(), Artifact: artifact, CapturedAt: time.Now().UTC(), Candidates: []SearchCandidate{{URL: "https://example.com/", Title: "Legacy"}}, UnresponsiveEngines: []any{}, ConservativeRequests: 2, ConservativeBytes: 18 << 20}
	if _, err := ReplaySearchReport(request.Ref(), legacy, store); err != nil {
		t.Fatal(err)
	}
	legacy.ConservativeBytes, _, _ = searchAllowance(boundedSearchVersion, 2)
	if _, err := ReplaySearchReport(request.Ref(), legacy, store); err == nil {
		t.Fatal("legacy reservation was silently reduced")
	}
}

func TestBoundedReplayRejectsAnInputThatTheNewEndpointWouldSkip(t *testing.T) {
	input, _, store, _ := searchFixture(t)
	input.Query = strings.Repeat("x", 500)
	encoded, _ := json.Marshal(input)
	request, _ := store.Put(bytes.NewReader(encoded), 1<<20)
	body := []byte(`{"results":[],"unresponsive_engines":[],"_bizdar_search_profile":"bounded-search-response-v1"}`)
	artifact, _ := store.Put(bytes.NewReader(body), boundedSearchBodyLimit)
	reserved, _, _ := searchAllowance(boundedSearchVersion, 2)
	saved := SearchReport{Status: "captured", Version: boundedSearchVersion, InputRef: request.Ref(), ReservationID: uuid(), Artifact: artifact, CapturedAt: time.Now().UTC(), Candidates: []SearchCandidate{}, UnresponsiveEngines: []any{}, ConservativeRequests: 2, ConservativeBytes: reserved}
	if _, err := ReplaySearchReport(request.Ref(), saved, store); err == nil {
		t.Fatal("new replay accepted an unsupported engine query")
	}
}
