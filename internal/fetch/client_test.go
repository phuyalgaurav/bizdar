package fetch

import (
	"context"
	"errors"
	"io"
	"math"
	"net/http"
	"net/netip"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type fakeResolver struct{ ips []netip.Addr }

func (f fakeResolver) LookupNetIP(context.Context, string, string) ([]netip.Addr, error) {
	return f.ips, nil
}

func TestPublicDestinations(t *testing.T) {
	for _, ip := range []string{"127.0.0.1", "10.0.0.1", "169.254.169.254", "100.100.100.200", "192.0.2.1", "198.18.1.2", "224.1.1.1", "::1", "::ffff:127.0.0.1", "fc00::1", "fe80::1", "64:ff9b::a00:1", "2002:a00:1::", "2001:db8::1", "2001::1"} {
		if PublicIP(netip.MustParseAddr(ip)) {
			t.Errorf("accepted special IP %s", ip)
		}
	}
	for _, ip := range []string{"8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "::ffff:8.8.8.8"} {
		if !PublicIP(netip.MustParseAddr(ip)) {
			t.Errorf("rejected public IP %s", ip)
		}
	}
	for _, raw := range []string{"file:///etc/passwd", "ftp://example.com/a", "http://user:pass@example.com/", "http://127.0.0.1/", "http://2130706433/", "http://localhost/", "http://example.com:8080/", "https://example.com/#fragment", "http://[::ffff:10.0.0.1]/", "http://example.com%2f@localhost/"} {
		if _, err := ParseURL(raw); err == nil {
			t.Errorf("accepted unsafe URL %s", raw)
		}
	}
	u, err := ParseURL("https://EXAMPLE.com.:443/a?q=x")
	if err != nil || u.String() != "https://example.com/a?q=x" {
		t.Fatalf("canonical URL: %v %v", u, err)
	}
	// A public answer cannot hide an accompanying private answer.
	_, err = publicAddresses(context.Background(), fakeResolver{[]netip.Addr{netip.MustParseAddr("8.8.8.8"), netip.MustParseAddr("10.0.0.1")}}, "example.com")
	if !errors.Is(err, ErrDestination) {
		t.Fatalf("mixed DNS accepted: %v", err)
	}
	_, err = publicAddresses(context.Background(), fakeResolver{}, "example.com")
	if !errors.Is(err, ErrDestination) {
		t.Fatal("empty DNS accepted")
	}
}

type fakeLedger struct {
	mu           sync.Mutex
	reservations []platform.BudgetReservation
	settlements  map[string][2]int64
	deny         bool
	settleErr    error
}

func (l *fakeLedger) Reserve(_ context.Context, r platform.BudgetReservation) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.deny {
		return errors.New("exhausted")
	}
	l.reservations = append(l.reservations, r)
	return nil
}
func (l *fakeLedger) Settle(_ context.Context, id string, requests, bytes int64) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.settleErr != nil {
		return l.settleErr
	}
	l.settlements[id] = [2]int64{requests, bytes}
	return nil
}

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func newTestClient(t *testing.T, max int64) (*Client, *fakeLedger) {
	t.Helper()
	store, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { store.Close() })
	ledger := &fakeLedger{settlements: map[string][2]int64{}}
	c, err := New(Config{BudgetID: "70000000-0000-4000-8000-000000000001", MaxBodyBytes: max, Timeout: time.Second,
		MinHostInterval: 2 * time.Second, Concurrency: 2, Profiles: []Profile{{Origin: "https://example.com", Rule: "test-metadata", EvidenceURL: "https://example.com/policy"},
			{Origin: "https://other.example.com", Rule: "test-metadata", EvidenceURL: "https://other.example.com/policy"}}}, ledger, store)
	if err != nil {
		t.Fatal(err)
	}
	// Shorten host waits only inside this package's test instance.
	c.cfg.MinHostInterval = 0
	return c, ledger
}

func TestStoragePressureStopsAcquisitionBeforeBudgetAndNetwork(t *testing.T) {
	for _, mode := range []string{"metadata", "rdf", "preview", "web"} {
		t.Run(mode, func(t *testing.T) {
			c, ledger := newTestClient(t, 128)
			held, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{MinFreeBytes: math.MaxUint64})
			if err != nil {
				t.Fatal(err)
			}
			defer held.Close()
			c.store = held
			c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
				t.Fatal("storage pressure must stop network dispatch")
				return nil, nil
			})
			ctx := context.Background()
			switch mode {
			case "metadata":
				_, err = c.Get(ctx, "https://example.com/catalog.json")
			case "rdf":
				_, err = c.GetRDF(ctx, "https://example.com/catalog.rdf")
			case "preview":
				_, err = c.GetPreview(ctx, "https://example.com/rows.csv", PreviewApproval{
					Rule: "test", EvidenceRef: "test", Origins: []string{"https://example.com"},
					ValidUntil: time.Now().Add(time.Hour), Format: "csv",
				})
			case "web":
				_, err = c.GetPage(ctx, "https://example.com/public", WebApproval{
					Rule: "test", EvidenceURL: "https://example.com/policy",
					Origins: []string{"https://example.com"}, ValidUntil: time.Now().Add(time.Hour),
				})
			}
			if !errors.Is(err, platform.ErrStoragePressure) || !errors.Is(err, ErrArtifactCapture) {
				t.Fatalf("expected retryable artifact pressure, got %v", err)
			}
			if len(ledger.reservations) != 0 || len(c.domainPages) != 0 {
				t.Fatal("storage pressure spent acquisition allowance")
			}
		})
	}
}

func response(status int, body string, headers http.Header) *http.Response {
	if headers == nil {
		headers = http.Header{}
	}
	if headers.Get("Content-Type") == "" {
		headers.Set("Content-Type", "application/json")
	}
	return &http.Response{StatusCode: status, Header: headers, Body: io.NopCloser(strings.NewReader(body))}
}

func TestCaptureAndRedirectAdmission(t *testing.T) {
	c, l := newTestClient(t, 128)
	c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		if r.URL.Host == "example.com" {
			return response(302, "", http.Header{"Location": []string{"https://other.example.com/final"}}), nil
		}
		return response(200, `{"dataset":[]}`, nil), nil
	})
	got, err := c.Get(context.Background(), "https://example.com/start")
	if err != nil {
		t.Fatal(err)
	}
	if len(got.Hops) != 2 || len(l.reservations) != 2 || len(l.settlements) != 2 || got.SourceURL != "https://other.example.com/final" {
		t.Fatalf("capture accounting: %+v", got)
	}
	data, err := c.store.Read(got.Artifact.SHA256, 128)
	if err != nil || string(data) != `{"dataset":[]}` {
		t.Fatalf("saved content: %s %v", data, err)
	}
	for _, target := range []string{"http://127.0.0.1/latest", "https://unknown.example.com/latest"} {
		c, l = newTestClient(t, 128)
		calls := 0
		c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
			calls++
			return response(302, "", http.Header{"Location": []string{target}}), nil
		})
		got, err = c.Get(context.Background(), "https://example.com/")
		if err == nil || calls != 1 || len(l.reservations) != 1 || len(got.Hops) != 1 {
			t.Fatalf("redirect bypass: %s %+v %v", target, got, err)
		}
	}
}

type brokenBody struct{ done bool }

func (b *brokenBody) Read(p []byte) (int, error) {
	if !b.done {
		b.done = true
		return copy(p, "partial"), nil
	}
	return 0, io.ErrUnexpectedEOF
}
func (*brokenBody) Close() error { return nil }

func TestCaptureFailuresDoNotPublish(t *testing.T) {
	for _, kind := range []string{"limit", "truncated", "compressed", "html", "status", "settlement", "transport", "budget"} {
		t.Run(kind, func(t *testing.T) {
			c, l := newTestClient(t, 10)
			calls := 0
			if kind == "budget" {
				l.deny = true
			}
			if kind == "settlement" {
				l.settleErr = errors.New("storage unavailable")
			}
			c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				switch kind {
				case "limit":
					return response(200, strings.Repeat("x", 100), nil), nil
				case "truncated":
					v := response(200, "", nil)
					v.Body = &brokenBody{}
					return v, nil
				case "compressed":
					return response(200, "gzip", http.Header{"Content-Encoding": []string{"gzip"}}), nil
				case "html":
					return response(200, "<html>", http.Header{"Content-Type": []string{"text/html"}}), nil
				case "status":
					return response(403, "denied", nil), nil
				case "transport":
					return nil, errors.New("connection lost")
				default:
					return response(200, "{}", nil), nil
				}
			})
			got, err := c.Get(context.Background(), "https://example.com/")
			if err == nil || got.Artifact.SHA256 != "" {
				t.Fatalf("failed fetch published: %+v %v", got, err)
			}
			if kind == "budget" && calls != 0 {
				t.Fatal("unreserved outbound work")
			}
			if kind == "transport" && len(l.settlements) != 0 {
				t.Fatal("uncertain transport spending refunded")
			}
			if kind == "limit" {
				for _, used := range l.settlements {
					if used[1] != 11 {
						t.Fatal("overflow sentinel not charged")
					}
				}
			}
		})
	}
}

func TestConcurrentHostAndGlobalAdmission(t *testing.T) {
	c, _ := newTestClient(t, 10)
	c.cfg.Timeout = 5 * time.Second
	c.cfg.MinHostInterval = 5 * time.Millisecond
	var global, maxGlobal atomic.Int32
	var mu sync.Mutex
	hosts := map[string]int{}
	starts := map[string][]time.Time{}
	c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		n := global.Add(1)
		for old := maxGlobal.Load(); n > old; old = maxGlobal.Load() {
			if maxGlobal.CompareAndSwap(old, n) {
				break
			}
		}
		mu.Lock()
		hosts[r.URL.Host]++
		if hosts[r.URL.Host] > 1 {
			t.Error("concurrent requests to one host")
		}
		starts[r.URL.Host] = append(starts[r.URL.Host], time.Now())
		mu.Unlock()
		time.Sleep(10 * time.Millisecond)
		mu.Lock()
		hosts[r.URL.Host]--
		mu.Unlock()
		global.Add(-1)
		return response(200, "{}", nil), nil
	})
	var wg sync.WaitGroup
	for i := range 12 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			host := "example.com"
			if i%2 == 0 {
				host = "other.example.com"
			}
			if _, err := c.Get(context.Background(), "https://"+host+"/"); err != nil {
				t.Error(err)
			}
		}()
	}
	wg.Wait()
	if maxGlobal.Load() > 2 {
		t.Fatal("global concurrency exceeded")
	}
	for _, times := range starts {
		for i := 1; i < len(times); i++ {
			if times[i].Sub(times[i-1]) < 5*time.Millisecond {
				t.Fatal("host interval bypass")
			}
		}
	}
}

func TestCooldownAndCancellation(t *testing.T) {
	c, l := newTestClient(t, 20)
	c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		return response(429, "slow down", http.Header{"Retry-After": []string{"120"}}), nil
	})
	if _, err := c.Get(context.Background(), "https://example.com/"); err == nil {
		t.Fatal("429 treated as success")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	if _, err := c.Get(ctx, "https://example.com/"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("cooldown not cancellable: %v", err)
	}
	if len(l.reservations) != 1 {
		t.Fatal("cooling host spent a new reservation")
	}
}

func TestPreviewUsesSharedControlsAndOneBodyAllowanceAcrossRedirects(t *testing.T) {
	c, l := newTestClient(t, 10)
	approval := PreviewApproval{Rule: "synthetic-rule", EvidenceRef: "urn:sha256:" + strings.Repeat("a", 64), Origins: []string{"https://example.com", "https://other.example.com"}, ValidUntil: time.Now().Add(time.Minute), Format: "csv"}
	calls := 0
	c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		if calls == 1 {
			return response(302, "123456", http.Header{"Location": []string{"https://other.example.com/rows.csv"}}), nil
		}
		return response(200, "123456", http.Header{"Content-Type": []string{"text/csv"}}), nil
	})
	got, err := c.GetPreview(context.Background(), "https://example.com/rows.csv", approval)
	if !errors.Is(err, ErrBodyLimit) || got.Artifact.SHA256 != "" || len(l.reservations) != 2 || l.reservations[1].ByteAllowance != 5 {
		t.Fatalf("redirect reset preview allowance: %+v %v", got, err)
	}
	for _, r := range l.reservations {
		if r.Extensions["acquisition.kind"] != "distribution_preview" {
			t.Fatal("wrong budget attribution")
		}
	}
	c, l = newTestClient(t, 100)
	c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		return response(200, "business_name,business_id\nSynthetic,1\n", http.Header{"Content-Type": []string{"text/csv"}}), nil
	})
	got, err = c.GetPreview(context.Background(), "https://example.com/rows.csv", approval)
	if err != nil || got.Artifact.SHA256 == "" || len(l.reservations) != 1 {
		t.Fatalf("CSV preview: %+v %v", got, err)
	}
	approval.ValidUntil = time.Now().Add(-time.Second)
	if _, err := c.GetPreview(context.Background(), "https://example.com/rows.csv", approval); !errors.Is(err, ErrPolicy) || len(l.reservations) != 1 {
		t.Fatal("expired preview dispatched")
	}
}

func TestApprovedFilePreviewCanCaptureGenericDownloadMIME(t *testing.T) {
	c, _ := newTestClient(t, 100)
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		return response(200, "business_name,business_id\nSynthetic,001\n", http.Header{"Content-Type": []string{"application/octet-stream"}}), nil
	})
	approval := PreviewApproval{Rule: "test", EvidenceRef: "urn:sha256:" + strings.Repeat("a", 64), Origins: []string{"https://example.com"}, ValidUntil: time.Now().Add(time.Minute), Format: "csv"}
	got, err := c.GetPreview(context.Background(), "https://example.com/rows.csv", approval)
	if err != nil || got.Artifact.SHA256 == "" || got.MIMEType != "application/octet-stream" {
		t.Fatalf("generic file MIME rejected: %+v %v", got, err)
	}
	// Generic binary MIME is not admitted for catalog metadata.
	if _, err := c.Get(context.Background(), "https://example.com/catalog.json"); err == nil {
		t.Fatal("generic MIME bypassed catalog parser gate")
	}
}

func TestHostCooldownSurvivesControllerRestart(t *testing.T) {
	c, _ := newTestClient(t, 100)
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		return response(429, "slow down", http.Header{"Retry-After": []string{"120"}}), nil
	})
	c.Get(context.Background(), "https://example.com/catalog.json")
	snapshot := c.HostSchedule()
	if !snapshot["example.com"].After(time.Now().Add(time.Minute)) {
		t.Fatal("Retry-After was not retained")
	}
	restarted, ledger := newTestClient(t, 100)
	if err := restarted.RestoreHostSchedule(snapshot); err != nil {
		t.Fatal(err)
	}
	restarted.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		t.Error("cooling host dispatched after restart")
		return response(200, "{}", nil), nil
	})
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Millisecond)
	defer cancel()
	if _, err := restarted.Get(ctx, "https://example.com/catalog.json"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("restored wait: %v", err)
	}
	if len(ledger.reservations) != 0 {
		t.Fatal("cooling host reserved a new request")
	}
}

func TestHostScheduleAcceptsPublicIPv6AndRejectsPrivateOrURLKeys(t *testing.T) {
	for _, host := range []string{"2606:4700:4700::1111", "example.com", "127.0.0.1", "example.com/path", "example.com:8080"} {
		c, _ := newTestClient(t, 100)
		err := c.RestoreHostSchedule(map[string]time.Time{host: time.Now().Add(time.Second)})
		valid := host == "2606:4700:4700::1111" || host == "example.com"
		if valid && err != nil || !valid && err == nil {
			t.Fatalf("host schedule validation %s: %v", host, err)
		}
	}
}

func TestRDFMetadataSharesAdmissionAndRestrictsMIME(t *testing.T) {
	for _, mimeType := range []string{"application/rdf+xml", "application/xml", "text/xml", "application/json", "text/html"} {
		t.Run(mimeType, func(t *testing.T) {
			c, l := newTestClient(t, 128)
			calls := 0
			c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				if !strings.Contains(r.Header.Get("Accept"), "application/rdf+xml") {
					t.Error("missing RDF accept header")
				}
				return response(200, "<rdf/>", http.Header{"Content-Type": []string{mimeType}}), nil
			})
			capture, err := c.GetRDF(context.Background(), "https://example.com/catalog.rdf")
			allowed := mimeType != "application/json" && mimeType != "text/html"
			if (err == nil) != allowed || calls != 1 || len(l.reservations) != 1 || len(l.settlements) != 1 || len(capture.Hops) != 1 {
				t.Fatalf("MIME/admission: %+v %v", capture, err)
			}
			if l.reservations[0].Extensions["acquisition.kind"] != "catalog_rdf_metadata" {
				t.Fatal("RDF ledger lineage missing")
			}
		})
	}
	c, l := newTestClient(t, 128)
	calls := 0
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) { calls++; return response(200, "<rdf/>", nil), nil })
	for _, u := range []string{"http://127.0.0.1/catalog.rdf", "https://unapproved.example.com/catalog.rdf"} {
		if _, err := c.GetRDF(context.Background(), u); err == nil {
			t.Fatal("RDF bypassed destination/profile checks")
		}
	}
	if calls != 0 || len(l.reservations) != 0 {
		t.Fatal("blocked RDF dispatched")
	}
	c, l = newTestClient(t, 128)
	l.deny = true
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) { t.Fatal("exhausted RDF dispatched"); return nil, nil })
	if _, err := c.GetRDF(context.Background(), "https://example.com/catalog.rdf"); err == nil {
		t.Fatal("RDF ignored exhausted budget")
	}
}

func TestRDFMetadataRedirectToPrivateOriginIsBlocked(t *testing.T) {
	c, l := newTestClient(t, 128)
	calls := 0
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		calls++
		return response(302, "redirect", http.Header{"Location": []string{"http://169.254.169.254/latest"}}), nil
	})
	capture, err := c.GetRDF(context.Background(), "https://example.com/catalog.rdf")
	if !errors.Is(err, ErrDestination) || calls != 1 || len(capture.Hops) != 1 || len(l.reservations) != 1 {
		t.Fatalf("RDF redirect bypass: %+v %v", capture, err)
	}
}

func TestUnapprovedRedirectReportsOriginWithoutLeakingPathOrQuery(t *testing.T) {
	c, _ := newTestClient(t, 128)
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		return response(301, "", http.Header{"Location": []string{"https://new.example.com/private-path?token=private-value"}}), nil
	})
	_, err := c.Get(context.Background(), "https://example.com/")
	if !errors.Is(err, ErrPolicy) || !strings.Contains(err.Error(), "https://new.example.com") || strings.Contains(err.Error(), "private-path") || strings.Contains(err.Error(), "private-value") {
		t.Fatalf("unsafe or unhelpful redirect disposition: %v", err)
	}
}

func TestPublisherDiscoveryAliasRequiresAnApprovedPublicOrigin(t *testing.T) {
	base, _ := newTestClient(t, 128)
	for _, alias := range []string{"http://127.0.0.1", "https://new.example.com", "https://other.example.com/api"} {
		cfg := base.cfg
		cfg.MinHostInterval = 2 * time.Second
		cfg.Profiles = append([]Profile{}, cfg.Profiles...)
		cfg.Profiles[0].DiscoveryFamily = "ckan"
		cfg.Profiles[0].DiscoveryOrigin = alias
		if c, err := New(cfg, base.ledger, base.store); err == nil {
			c.Close()
			t.Fatalf("unapproved/unsafe publisher alias accepted: %s", alias)
		}
	}
	cfg := base.cfg
	cfg.MinHostInterval = 2 * time.Second
	cfg.Profiles = append([]Profile{}, cfg.Profiles...)
	cfg.Profiles[0].DiscoveryFamily = "ckan"
	cfg.Profiles[0].DiscoveryOrigin = "https://other.example.com"
	cfg.Profiles[0].DiscoveryCountries = []string{"GB"}
	c, err := New(cfg, base.ledger, base.store)
	if err != nil {
		t.Fatal(err)
	}
	c.Close()
	cfg.Profiles[0].DiscoveryCountries = []string{"United Kingdom"}
	if c, err := New(cfg, base.ledger, base.store); err == nil {
		c.Close()
		t.Fatal("invalid discovery country was inferred")
	}
}
