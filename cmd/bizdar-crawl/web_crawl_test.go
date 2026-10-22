package main

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type webGetterFunc func(context.Context, string, fetch.WebApproval) (fetch.WebCapture, error)

func (f webGetterFunc) GetPage(ctx context.Context, raw string, a fetch.WebApproval) (fetch.WebCapture, error) {
	return f(ctx, raw, a)
}

func syntheticWebCrawl(t *testing.T) (webInput, *frontier.WebQueue, *platform.ArtifactStore) {
	t.Helper()
	input := webInput{Version: "web-crawl-input-v1", URL: "https://example.com/", MaxPages: 8, RefreshUTC: time.Now().UTC().Format("2006-01-02"), Approval: fetch.WebApproval{Rule: "synthetic-web-crawl", EvidenceURL: "https://example.com/terms", Origins: []string{"https://example.com"}, ValidUntil: time.Now().Add(time.Hour)}}
	q, err := frontier.NewWeb(input.URL, input.Approval)
	if err != nil {
		t.Fatal(err)
	}
	s, err := platform.NewArtifactStoreWithPolicy(t.TempDir(), platform.StoragePolicy{})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.Close() })
	return input, q, s
}

func syntheticWebPage(t *testing.T, s *platform.ArtifactStore, raw, body string) fetch.WebCapture {
	t.Helper()
	a, err := s.Put(strings.NewReader(body), 2<<20)
	if err != nil {
		t.Fatal(err)
	}
	return fetch.WebCapture{Version: "public-web-capture-v2", RobotsPolicy: "not-enforced-user-instruction-v1", Capture: fetch.Capture{RequestedURL: raw, SourceURL: raw, CapturedAt: time.Now().UTC(), MIMEType: "text/html", Artifact: a, Hops: []fetch.Hop{{URL: raw, Status: 200}}}, DomainAttempts: []fetch.DomainAttempt{{Ordinal: 1}}}
}

func TestWebCrawlFollowsRelevantLinksAndKeepsRedirectAndDuplicateLineage(t *testing.T) {
	input, queue, store := syntheticWebCrawl(t)
	calls := []string{}
	client := webGetterFunc(func(_ context.Context, raw string, _ fetch.WebApproval) (fetch.WebCapture, error) {
		calls = append(calls, raw)
		body := "<html>same services copy</html>"
		if raw == input.URL {
			body = `<a href="/services">Services</a><a href="/contact">Contact</a><a href="/reach">Reach</a><a href="/about">About</a>`
		}
		page := syntheticWebPage(t, store, raw, body)
		if strings.HasSuffix(raw, "/contact") {
			page.Capture.SourceURL = "https://example.com/reach"
			page.Capture.Hops[0].Status = 302
			page.Capture.Hops = append(page.Capture.Hops, fetch.Hop{URL: page.Capture.SourceURL, Status: 200})
			page.DomainAttempts = append(page.DomainAttempts, fetch.DomainAttempt{Ordinal: 2})
		}
		return page, nil
	})
	r, err := crawlWeb(context.Background(), input, "urn:sha256:synthetic-input", queue, client, store)
	want := []string{input.URL, "https://example.com/contact", "https://example.com/services", "https://example.com/about"}
	if err != nil || r.Status != "completed" || fmt.Sprint(calls) != fmt.Sprint(want) || len(r.Events) != 4 || len(r.Pending) != 0 {
		t.Fatalf("crawl: %+v %v calls %+v", r, err, calls)
	}
	if r.Events[2].DuplicateOf != "https://example.com/contact" || r.Events[3].DuplicateOf == "" || len(r.Events[2].Links) != 0 || r.Events[1].Entry.Artifact != r.Events[0].Capture.Capture.Artifact.Ref() {
		t.Fatal("duplicate expansion or lost parent lineage", r)
	}
}

func TestWebCrawlStopsAtEightPossibleAttemptsIncludingRedirectHops(t *testing.T) {
	for _, redirectCount := range []int{1, 4} {
		input, queue, store := syntheticWebCrawl(t)
		attempts, calls := 0, 0
		client := webGetterFunc(func(_ context.Context, raw string, _ fetch.WebApproval) (fetch.WebCapture, error) {
			calls++
			body := ""
			for n := 0; n < 20; n++ {
				body += `<a href="/page-` + string(rune('a'+n)) + `">Page</a>`
			}
			page := syntheticWebPage(t, store, raw, body)
			page.DomainAttempts = make([]fetch.DomainAttempt, redirectCount)
			attempts += redirectCount
			return page, nil
		})
		r, err := crawlWeb(context.Background(), input, "urn:sha256:synthetic", queue, client, store)
		if err != nil || r.Status != "bounded" || r.StopReason != "eight_attempt_baseline" || attempts != 8 || calls != 8/redirectCount || len(r.Pending) == 0 {
			t.Fatalf("page allowance reset: %+v attempts %d calls %d %v", r, attempts, calls, err)
		}
	}
}

func TestWebCrawlStopsEntireSiteOnActualErrorOrSharedDefer(t *testing.T) {
	for _, status := range []int{403, 404, 429, 503} {
		input, queue, store := syntheticWebCrawl(t)
		calls := 0
		failure := &fetch.HTTPStatusError{Status: status, Kind: "business_html", RetryAt: time.Now().Add(time.Hour)}
		client := webGetterFunc(func(_ context.Context, raw string, _ fetch.WebApproval) (fetch.WebCapture, error) {
			calls++
			if calls == 1 {
				return syntheticWebPage(t, store, raw, `<a href="/contact">Contact</a><a href="/about">About</a>`), nil
			}
			return fetch.WebCapture{Capture: fetch.Capture{RequestedURL: raw, Hops: []fetch.Hop{{URL: raw, Status: status}}}}, failure
		})
		r, err := crawlWeb(context.Background(), input, "urn:sha256:synthetic", queue, client, store)
		want, _ := webFailure(failure)
		if !errors.Is(err, failure) || r.Status != want || calls != 2 || len(r.Pending) != 1 || r.Events[1].Error == "" || r.StopReason != "capture_error" {
			t.Fatalf("site error ignored: %+v %v", r, err)
		}
	}
}

func TestWebCrawlParserLimitAndMissingArtifactRemainExplicit(t *testing.T) {
	for _, kind := range []string{"parser", "missing"} {
		input, queue, store := syntheticWebCrawl(t)
		client := webGetterFunc(func(_ context.Context, raw string, _ fetch.WebApproval) (fetch.WebCapture, error) {
			page := syntheticWebPage(t, store, raw, string([]byte{0xff}))
			if kind == "missing" {
				page.Capture.Artifact.SHA256 = strings.Repeat("0", 64)
			}
			return page, nil
		})
		r, err := crawlWeb(context.Background(), input, "urn:sha256:synthetic", queue, client, store)
		if kind == "parser" && (err != nil || r.Status != "bounded" || r.Events[0].NavigationError == "") {
			t.Fatal("parser limit hidden", r, err)
		}
		if kind == "missing" && (err == nil || r.Status != "failed" || r.StopReason != "artifact_read_error") {
			t.Fatal("missing artifact treated as captured navigation", r, err)
		}
	}
}

func TestCancelledWebCrawlRetainsUnattemptedFrontier(t *testing.T) {
	input, queue, store := syntheticWebCrawl(t)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	client := webGetterFunc(func(context.Context, string, fetch.WebApproval) (fetch.WebCapture, error) {
		t.Fatal("cancelled crawl dispatched")
		return fetch.WebCapture{}, nil
	})
	r, err := crawlWeb(ctx, input, "urn:sha256:synthetic", queue, client, store)
	if !errors.Is(err, context.Canceled) || len(r.Pending) != 1 || len(r.Events) != 0 || r.StopReason != "cancelled" {
		t.Fatal("cancel lost pending page", r, err)
	}
}
