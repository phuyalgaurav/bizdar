package fetch

import (
	"context"
	"errors"
	"net/http"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func webApproval() WebApproval {
	return WebApproval{Rule: "synthetic-web-policy", EvidenceURL: "https://example.com/terms", Origins: []string{"https://example.com", "https://other.example.com"}, ValidUntil: time.Now().Add(time.Hour)}
}
func webResponse(status int, body, mime string) *http.Response {
	return response(status, body, http.Header{"Content-Type": []string{mime}})
}

func TestWebDirectCaptureIgnoresRobotsGuidanceButUsesLedgerAndStore(t *testing.T) {
	for _, mime := range []string{"text/html", "application/xhtml+xml", "text/plain"} {
		t.Run(mime, func(t *testing.T) {
			c, l := newTestClient(t, 8<<20)
			calls := 0
			c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				if r.URL.Path == "/robots.txt" {
					t.Fatal("unrequested robots gate")
				}
				if r.URL.Path != "/public" {
					t.Fatal("unexpected network request")
				}
				if !strings.HasPrefix(r.Header.Get("User-Agent"), "Bizdar/") || strings.Contains(r.Header.Get("User-Agent"), "robots respected") || r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" {
					t.Fatal("incorrect identity/credentials")
				}
				if d, ok := r.Context().Deadline(); !ok || time.Until(d) > 15*time.Second {
					t.Fatal("unbounded page deadline")
				}
				resp := webResponse(200, "Stored public evidence", mime)
				resp.Header.Set("X-Robots-Tag", "noindex, nofollow")
				return resp, nil
			})
			got, err := c.GetPage(context.Background(), "https://example.com/public", webApproval())
			if err != nil || calls != 1 || len(l.reservations) != 1 || len(l.settlements) != 1 {
				t.Fatalf("direct capture failed: %+v %v", got, err)
			}
			if got.Version != "public-web-capture-v2" || got.RobotsPolicy != "not-enforced-user-instruction-v1" {
				t.Fatal("missing explicit acquisition behavior")
			}
			body, err := c.store.Read(got.Capture.Artifact.SHA256, 2<<20)
			if err != nil || string(body) != "Stored public evidence" {
				t.Fatal("lost raw evidence", err)
			}
			r := l.reservations[0]
			if r.Extensions["acquisition.kind"] != "business_html" || r.ByteAllowance != (2<<20)+1 {
				t.Fatal("wrong kind or purpose cap")
			}
		})
	}
}

func TestActualWebHTTPFailuresStopWithoutRetryOrUsableArtifact(t *testing.T) {
	for _, status := range []int{401, 403, 404, 407, 429, 500, 503} {
		t.Run(http.StatusText(status), func(t *testing.T) {
			c, l := newTestClient(t, 8<<20)
			calls := 0
			c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
				calls++
				return webResponse(status, "actual server error", "text/html"), nil
			})
			got, err := c.GetPage(context.Background(), "https://example.com/public", webApproval())
			var failure *HTTPStatusError
			if !errors.As(err, &failure) || failure.Status != status || calls != 1 || got.Capture.Artifact.SHA256 != "" {
				t.Fatalf("HTTP block ignored: %+v %v", got, err)
			}
			if len(l.reservations) != 1 || len(l.settlements) != 1 || got.Capture.Hops[0].Status != status {
				t.Fatal("server failure not accounted")
			}
			if (status == 429 || status == 503) && time.Until(failure.RetryAt) < 55*time.Second {
				t.Fatal("actual backoff lost")
			}
		})
	}
}

func TestWebRedirectsUsePublicApprovedOriginsAndRemainingPageBudget(t *testing.T) {
	for _, kind := range []string{"success", "private", "unknown", "downgrade", "overflow"} {
		t.Run(kind, func(t *testing.T) {
			c, l := newTestClient(t, 8<<20)
			calls := 0
			c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
				calls++
				if r.URL.Path == "/robots.txt" {
					t.Fatal("robots requested")
				}
				if calls == 1 {
					target := "https://other.example.com/final"
					body := ""
					switch kind {
					case "private":
						target = "http://169.254.169.254/latest"
					case "unknown":
						target = "https://unapproved.example.com/"
					case "downgrade":
						target = "http://example.com/"
					case "overflow":
						body = strings.Repeat("x", 1<<20)
					}
					return response(302, body, http.Header{"Location": []string{target}}), nil
				}
				body := "<html>public</html>"
				if kind == "overflow" {
					body = strings.Repeat("x", (1<<20)+1)
				}
				return webResponse(200, body, "text/html"), nil
			})
			got, err := c.GetPage(context.Background(), "https://example.com/start", webApproval())
			if kind == "success" {
				if err != nil || calls != 2 || got.Capture.Artifact.SHA256 == "" {
					t.Fatal("approved redirect failed", err)
				}
				return
			}
			if err == nil || got.Capture.Artifact.SHA256 != "" {
				t.Fatalf("redirect gate bypass: %+v %v", got, err)
			}
			if kind == "overflow" {
				if !errors.Is(err, ErrBodyLimit) || calls != 2 || got.Capture.Hops[1].BodyBytes != (1<<20)+1 || l.reservations[1].ByteAllowance != (1<<20)+1 {
					t.Fatal("redirect reset page cap", err)
				}
			} else if calls != 1 || len(l.reservations) != 1 {
				t.Fatal("unapproved redirect dispatched")
			}
		})
	}
}

func TestWebAdmissionAndTransportFailuresDoNotPublish(t *testing.T) {
	for _, kind := range []string{"expired", "private_approval", "budget", "dot", "encoded_dot", "backslash", "oversized", "compressed", "truncated", "transport"} {
		t.Run(kind, func(t *testing.T) {
			c, l := newTestClient(t, 8<<20)
			approval := webApproval()
			raw := "https://example.com/public"
			calls := 0
			if kind == "expired" {
				approval.ValidUntil = time.Now().Add(-time.Second)
			}
			if kind == "private_approval" {
				approval.Origins = []string{"http://127.0.0.1"}
			}
			if kind == "budget" {
				l.deny = true
			}
			if kind == "dot" {
				raw = "https://example.com/public/../private"
			}
			if kind == "encoded_dot" {
				raw = "https://example.com/public/%2e%2e/private"
			}
			if kind == "backslash" {
				raw = "https://example.com/public\\private"
			}
			c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
				calls++
				switch kind {
				case "oversized":
					return webResponse(200, strings.Repeat("x", (2<<20)+1), "text/html"), nil
				case "compressed":
					return response(200, "gzip", http.Header{"Content-Type": []string{"text/html"}, "Content-Encoding": []string{"gzip"}}), nil
				case "truncated":
					resp := webResponse(200, "", "text/html")
					resp.Body = &brokenBody{}
					return resp, nil
				default:
					return nil, errors.New("transport unavailable")
				}
			})
			got, err := c.GetPage(context.Background(), raw, approval)
			if err == nil || got.Capture.Artifact.SHA256 != "" {
				t.Fatalf("failed capture published: %+v %v", got, err)
			}
			if kind == "expired" || kind == "private_approval" || kind == "budget" || kind == "dot" || kind == "encoded_dot" || kind == "backslash" {
				if calls != 0 {
					t.Fatal("pre-admission network request")
				}
			}
			if kind == "transport" || kind == "truncated" {
				if len(l.settlements) != 0 {
					t.Fatal("unknown spending refunded")
				}
			}
		})
	}
}

func TestActualWebRetryAfterAlsoGatesReplacementCatalogController(t *testing.T) {
	c, l := newTestClient(t, 8<<20)
	c.cfg.MinHostInterval = 2 * time.Second
	state := filepath.Join(t.TempDir(), "egress")
	a, err := NewSharedAdmission(state, 2, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer a.Close()
	c.admission = a
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		resp := webResponse(429, "rate limited", "text/plain")
		resp.Header.Set("Retry-After", "30")
		return resp, nil
	})
	_, err = c.GetPage(context.Background(), "https://example.com/public", webApproval())
	var failure *HTTPStatusError
	if !errors.As(err, &failure) || len(l.reservations) != 1 || time.Until(failure.RetryAt) < 28*time.Second {
		t.Fatalf("actual backoff not retained: %v", err)
	}
	replacement, l2 := newTestClient(t, 8<<20)
	replacement.cfg.MinHostInterval = 2 * time.Second
	a2, err := NewSharedAdmission(state, 2, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer a2.Close()
	replacement.admission = a2
	replacement.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		t.Fatal("replacement dispatched during actual server backoff")
		return nil, nil
	})
	_, err = replacement.Get(context.Background(), "https://example.com/metadata")
	var delayed *AdmissionDelay
	if !errors.As(err, &delayed) || len(l2.reservations) != 0 {
		t.Fatalf("replacement lost Retry-After: %v", err)
	}
}

func TestWebBranchesDuplicatesErrorsAndUncertainWorkShareOneAllowance(t *testing.T) {
	c, l := newTestClient(t, 8<<20)
	calls := 0
	approval := webApproval()
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		calls++
		switch calls {
		case 2:
			return webResponse(403, "denied", "text/html"), nil
		case 3:
			return nil, errors.New("uncertain transport failure")
		default:
			return webResponse(200, "<html>evidence</html>", "text/html"), nil
		}
	})
	for n := 1; n <= 8; n++ {
		raw := "https://example.com/repeated"
		if n%2 == 0 {
			raw = "https://other.example.com/branch"
		}
		got, err := c.GetPage(context.Background(), raw, approval)
		if n != 2 && n != 3 && err != nil {
			t.Fatal(err)
		}
		if len(got.DomainAttempts) != 1 || got.DomainAttempts[0].Domain != "example.com" || got.DomainAttempts[0].Ordinal != n || got.DomainAttempts[0].ReservationID != got.Capture.Hops[0].ReservationID {
			t.Fatalf("lost attempt provenance: %+v", got)
		}
	}
	got, err := c.GetPage(context.Background(), "https://example.com/another-branch", approval)
	var exhausted *DomainLimitError
	if !errors.As(err, &exhausted) || calls != 8 || len(got.DomainAttempts) != 0 {
		t.Fatalf("new branch reset allowance: %+v %v", got, err)
	}
	last := l.reservations[len(l.reservations)-1]
	if used := l.settlements[last.ReservationID]; used != [2]int64{0, 0} {
		t.Fatal("unsent quota rejection was not refunded", used)
	}
}

func TestEverySameDomainRedirectConsumesTheSharedHTMLCeiling(t *testing.T) {
	c, _ := newTestClient(t, 8<<20)
	calls := 0
	c.transport = roundTrip(func(r *http.Request) (*http.Response, error) {
		calls++
		if r.URL.Host == "example.com" {
			return response(302, "", http.Header{"Location": []string{"https://other.example.com/final"}}), nil
		}
		return webResponse(200, "<html>evidence</html>", "text/html"), nil
	})
	for n := 0; n < 4; n++ {
		got, err := c.GetPage(context.Background(), "https://example.com/start", webApproval())
		if err != nil || len(got.DomainAttempts) != 2 || got.DomainAttempts[1].Ordinal != 2*n+2 {
			t.Fatalf("redirect allowance: %+v %v", got, err)
		}
	}
	_, err := c.GetPage(context.Background(), "https://other.example.com/direct", webApproval())
	var exhausted *DomainLimitError
	if !errors.As(err, &exhausted) || calls != 8 {
		t.Fatal("redirect work bypassed ceiling", err, calls)
	}
}
