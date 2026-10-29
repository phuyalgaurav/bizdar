package fetch

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func exaFixture(t *testing.T) (SearchInput, *fakeLedger, *platform.ArtifactStore, *SharedAdmission) {
	_, ledger, store, admission := searchFixture(t)
	return SearchInput{Version: ExaInputVersion, Origin: exaOrigin, Query: "Synthetic Plumbing Ontario 5192172389", Engines: []string{"exa"}}, ledger, store, admission
}
func exaReply(text string) string {
	body, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "result": map[string]any{"content": []any{map[string]any{"type": "text", "text": text}}}})
	return "event: message\ndata: " + string(body) + "\n\n"
}

const exaText = "Title: Synthetic Plumbing\nURL: https://synthetic.example/\nPublished: N/A\nAuthor: N/A\nHighlights:\nCall 519-217-2389\n\n---\n\nTitle: Hosted Company\nURL: https://synthetic.jobbersites.com/\nPublished: N/A\nHighlights:\nHosted company site"

func exaHTTP(status int, body string) *http.Response {
	return response(status, body, http.Header{"Content-Type": []string{"text/event-stream"}})
}

func TestExaFixedAnonymousTransportFundingAndOfflineReplay(t *testing.T) {
	input, ledger, store, admission := exaFixture(t)
	content := "Published: N/A\nAuthor: N/A\nHighlights:\nCall 519-217-2389" +
		"\n---\nSearch\nWebsite: https://company.example/"
	raw := exaReply(strings.Replace(exaText, "Published: N/A\nAuthor: N/A\nHighlights:\nCall 519-217-2389", content, 1))
	calls := 0
	transport := roundTrip(func(req *http.Request) (*http.Response, error) {
		calls++
		body, _ := io.ReadAll(req.Body)
		if req.Method != "POST" || req.URL.String() != exaOrigin+"/mcp" || req.Header.Get("Authorization") != "" || req.Header.Get("Cookie") != "" || req.Header.Get("MCP-Protocol-Version") != "2025-03-26" || !bytes.Equal(body, exaRequest(input)) {
			t.Fatal("MCP request escaped anonymous fixed request")
		}
		if len(ledger.reservations) != 1 {
			t.Fatal("MCP dispatched before funding")
		}
		return exaHTTP(200, raw), nil
	})
	result, err := searchExa(context.Background(), input, "test-budget", ledger, store, admission, transport)
	if err != nil {
		t.Fatal(err)
	}
	if calls != 1 || result.Version != ExaSearchVersion || result.UpstreamWireBytesKnown || len(result.Candidates) != 2 || result.Candidates[1].URL != "https://synthetic.jobbersites.com/" {
		t.Fatalf("invalid discovery report: %+v", result)
	}
	reserved := ledger.reservations[0]
	if reserved.RequestAllowance != 1 || reserved.ByteAllowance != exaAllowance || reserved.Extensions["acquisition.exa_quota_ordinal"] != 1 || ledger.settlements[result.ReservationID] != [2]int64{1, exaAllowance} {
		t.Fatal("MCP allowance or durable quota differs")
	}
	body, err := store.Read(result.Artifact.SHA256, searchBodyLimit)
	if err != nil {
		t.Fatal(err)
	}
	var envelope exaEnvelope
	json.Unmarshal(body, &envelope)
	if envelope.Response != raw || envelope.Results[0].Content != content {
		t.Fatal("provider bytes or discovery content lost")
	}
	request, _ := json.Marshal(input)
	artifact, err := store.Put(bytes.NewReader(request), 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	result.InputRef = artifact.Ref()
	replay, err := ReplaySearchReport(result.InputRef, result, store)
	if err != nil || !reflect.DeepEqual(replay, result) {
		t.Fatalf("offline MCP replay: %v", err)
	}
	if calls != 1 || len(ledger.reservations) != 1 {
		t.Fatal("offline replay dispatched or recharged")
	}
	envelope.Results[0].URL = "https://other.example/"
	changed, _ := json.Marshal(envelope)
	result.Artifact, _ = store.Put(bytes.NewReader(changed), searchBodyLimit)
	if _, err = ReplaySearchReport(result.InputRef, result, store); err == nil {
		t.Fatal("edited normalized results replayed without original bytes")
	}
}

func TestExaOpaquePageRulesKeepEveryLaterResultAndWebsiteLink(t *testing.T) {
	first := "Title: Synthetic Directory\nURL: https://directory.example/\nHighlights:\nPhone 202-555-0100"
	content := "\n---\nSearch\nWebsite: https://company.example/\n\n---\n\nMore page text"
	last := "\n---\nTitle: Hosted Company\nURL: https://company.jobbersites.com/\nHosted site"
	results, err := exaResults([]byte(exaReply(first+content+last)), "text/event-stream")
	if err != nil || len(results) != 2 || results[1].URL != "https://company.jobbersites.com/" || results[0].Content != "Highlights:\nPhone 202-555-0100"+content {
		t.Fatalf("opaque page content or later result lost: %+v, %v", results, err)
	}
	legacy, err := exaResults([]byte(exaReply(exaText)), "text/event-stream")
	if err != nil || len(legacy) != 2 || legacy[0].Content != "Published: N/A\nAuthor: N/A\nHighlights:\nCall 519-217-2389" {
		t.Fatal("historical normalization changed")
	}
}

func TestExaParserRejectsErrorsAmbiguityAndTruncation(t *testing.T) {
	for _, test := range []struct{ name, mime, body string }{
		{"rpc-error", "application/json", `{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"unavailable"}}`},
		{"tool-error", "application/json", `{"jsonrpc":"2.0","id":1,"result":{"isError":true,"content":[{"type":"text","text":"unavailable"}]}}`},
		{"duplicate", "application/json", `{"jsonrpc":"2.0","id":1,"id":2,"result":{}}`},
		{"wrong-id", "application/json", `{"jsonrpc":"2.0","id":2,"result":{}}`},
		{"nested-duplicate", "application/json", `{"jsonrpc":"2.0","id":1,"result":{"content":[],"content":[]}}`},
		{"trailing", "application/json", `{"jsonrpc":"2.0","id":1} {}`},
		{"incomplete", "text/event-stream", `data: {"jsonrpc":"2.0","id":1`},
		{"multiple-events", "text/event-stream", exaReply(exaText) + exaReply(exaText)},
		{"html", "text/html", "<html>Verification required</html>"},
		{"format-change", "text/event-stream", exaReply("No results found")},
		{"partial-header", "text/event-stream", exaReply(exaText + "\n---\nTitle: Unfinished")},
		{"url-without-title", "text/event-stream", exaReply(exaText + "\n---\nURL: https://company.example/")},
		{"changed-header", "text/event-stream", exaReply(exaText + "\n---\ntitle: Changed\nurl: https://company.example/")},
		{"empty-fragment", "text/event-stream", exaReply(exaText + "\n---\n")},
		{"overlong", "application/json", strings.Repeat(" ", exaBodyLimit+1)},
	} {
		t.Run(test.name, func(t *testing.T) {
			if _, err := exaResults([]byte(test.body), test.mime); err == nil {
				t.Fatal("invalid MCP response accepted")
			}
		})
	}
	if _, err := exaResults([]byte(`{"jsonrpc":"2.0","id":1,"error":{"message":"free rate limit reached"}}`), "application/json"); !errors.Is(err, errExaRateLimit) {
		t.Fatal("MCP rate limit not recognized")
	}
}

func TestExaRejectedResponsesRetainChargesAndReceipts(t *testing.T) {
	for _, kind := range []string{"redirect", "403", "429", "rpc-rate-limit", "schema-change", "oversize", "partial", "invalid-utf8"} {
		t.Run(kind, func(t *testing.T) {
			input, ledger, store, admission := exaFixture(t)
			calls := 0
			transport := roundTrip(func(*http.Request) (*http.Response, error) {
				calls++
				r := exaHTTP(200, exaReply(exaText))
				switch kind {
				case "redirect":
					r.StatusCode = 302
					r.Header.Set("Location", "https://elsewhere.example/")
				case "403":
					r.StatusCode = 403
				case "429":
					r.StatusCode = 429
					r.Header.Set("Retry-After", "172800")
				case "rpc-rate-limit":
					r = exaHTTP(200, "data: {\"jsonrpc\":\"2.0\",\"id\":1,\"error\":{\"message\":\"free rate limit\"}}\n\n")
				case "schema-change":
					r = exaHTTP(200, exaReply("changed format"))
				case "oversize":
					r = exaHTTP(200, strings.Repeat("x", exaBodyLimit+1))
				case "partial":
					r.Body = io.NopCloser(&exaBrokenReader{})
				case "invalid-utf8":
					r.Body = io.NopCloser(bytes.NewReader([]byte{0xff, 0xfe}))
				}
				return r, nil
			})
			result, err := searchExa(context.Background(), input, "test-budget", ledger, store, admission, transport)
			if err == nil || calls != 1 || len(ledger.reservations) != 1 || len(ledger.settlements) != 0 || result.ReservationID == "" {
				t.Fatalf("rejected transfer accounting changed: %v", err)
			}
			if kind != "oversize" && kind != "partial" {
				body, err := store.Read(result.Artifact.SHA256, searchBodyLimit)
				if err != nil {
					t.Fatal("rejection receipt unavailable")
				}
				if kind == "invalid-utf8" && !bytes.Equal(body, []byte{0xff, 0xfe}) {
					t.Fatal("invalid provider bytes were replaced instead of retained")
				}
			}
			if kind == "403" || kind == "429" || kind == "rpc-rate-limit" {
				_, err = searchExa(context.Background(), input, "test-budget", ledger, store, admission, transport)
				var delay *AdmissionDelay
				if !errors.As(err, &delay) || time.Until(delay.Until) < 23*time.Hour || calls != 1 || len(ledger.reservations) != 1 {
					t.Fatal("provider hold did not precede new funding")
				}
				if kind == "429" && time.Until(delay.Until) < 47*time.Hour {
					t.Fatal("longer numeric Retry-After was ignored")
				}
			}
		})
	}
}

type exaBrokenReader struct{}

func (*exaBrokenReader) Read(p []byte) (int, error) { return copy(p, "partial"), io.ErrUnexpectedEOF }

func TestExaQuotaSurvivesRestartAndNeverRefillsBeforeItsOriginalWindow(t *testing.T) {
	input, ledger, store, admission := exaFixture(t)
	started := time.Now().UTC().Add(-time.Hour)
	if err := admission.write("anonymous-exa-quota.json", exaQuota{Version: exaProfile, Host: exaHost, StartedAt: started, Used: exaDailyLimit}); err != nil {
		t.Fatal(err)
	}
	path := admission.root.Name()
	admission.Close()
	admission, err := NewSharedAdmission(path, 8, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer admission.Close()
	calls := 0
	transport := roundTrip(func(*http.Request) (*http.Response, error) { calls++; return exaHTTP(200, exaReply(exaText)), nil })
	_, err = searchExa(context.Background(), input, "test-budget", ledger, store, admission, transport)
	var delay *AdmissionDelay
	if !errors.As(err, &delay) || !delay.Until.Equal(started.Add(24*time.Hour)) || calls != 0 || len(ledger.reservations) != 0 {
		t.Fatal("anonymous quota bypassed before funding")
	}
	var retained exaQuota
	if err := admission.read("anonymous-exa-quota.json", &retained); err != nil || retained.Used != 40 || !retained.StartedAt.Equal(started) {
		t.Fatal("held quota was reset or renewed")
	}
}

func TestExaQuotaCorruptionFailsClosedAndClockRollbackDoesNotResetUsage(t *testing.T) {
	for _, bad := range []bool{true, false} {
		t.Run(map[bool]string{true: "corrupt", false: "clock-rollback"}[bad], func(t *testing.T) {
			input, ledger, store, admission := exaFixture(t)
			if bad {
				if err := os.WriteFile(admission.root.Name()+"/anonymous-exa-quota.json", []byte("garbage"), 0600); err != nil {
					t.Fatal(err)
				}
			} else {
				admission.write("anonymous-exa-quota.json", exaQuota{Version: exaProfile, Host: exaHost, StartedAt: time.Now().Add(time.Hour), Used: 12})
			}
			calls := 0
			_, err := searchExa(context.Background(), input, "test-budget", ledger, store, admission, roundTrip(func(*http.Request) (*http.Response, error) { calls++; return exaHTTP(200, exaReply(exaText)), nil }))
			if err == nil || calls != 0 || len(ledger.reservations) != 0 {
				t.Fatal("invalid quota dispatched")
			}
		})
	}
}

func TestExaInputCannotBroadenEndpointOrEnterLegacySearchVersion(t *testing.T) {
	input, _, _, _ := exaFixture(t)
	for _, mutate := range []func(*SearchInput){
		func(i *SearchInput) { i.Origin = "https://mcp.exa.ai.evil.example" },
		func(i *SearchInput) { i.Origin = "https://user:secret@mcp.exa.ai" },
		func(i *SearchInput) { i.Origin = "https://mcp.exa.ai:443" },
		func(i *SearchInput) { i.Origin = "http://mcp.exa.ai" },
		func(i *SearchInput) { i.Query = "x\nother" },
		func(i *SearchInput) { i.Query = strings.Repeat("x", 500) },
		func(i *SearchInput) { i.Version = "local-business-search-v1"; i.Origin = "http://127.0.0.1:8888" },
		func(i *SearchInput) { i.Engines = []string{"exa", "brave"} },
	} {
		changed := input
		mutate(&changed)
		if err := changed.Validate(); err == nil {
			t.Fatal("broadened MCP input accepted")
		}
	}
}

func TestExaQuotaCountsUncertainAttemptsAndOnlyRollsAfterTwentyFourHours(t *testing.T) {
	_, _, _, admission := exaFixture(t)
	now := time.Now().UTC()
	started := now.Add(-23 * time.Hour)
	admission.write("anonymous-exa-quota.json", exaQuota{Version: exaProfile, Host: exaHost, StartedAt: started, Used: 39})
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	lease, err := admission.Acquire(ctx, exaHost)
	if err != nil {
		t.Fatal(err)
	}
	defer lease.Release()
	last, err := lease.useExaQuota(now)
	if err != nil || last.Used != 40 || !last.StartedAt.Equal(started) {
		t.Fatal("last attempt was not conservatively retained")
	}
	_, err = lease.useExaQuota(now.Add(time.Minute))
	var delay *AdmissionDelay
	if !errors.As(err, &delay) || !delay.Until.Equal(started.Add(24*time.Hour)) {
		t.Fatal("quota refilled early")
	}
	next, err := lease.useExaQuota(now.Add(2 * time.Hour))
	if err != nil || next.Used != 1 || !next.StartedAt.Equal(now.Add(2*time.Hour)) {
		t.Fatal("expired quota did not begin a new bounded window")
	}
}
