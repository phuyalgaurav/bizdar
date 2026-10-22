package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type webPageGetter interface {
	GetPage(context.Context, string, fetch.WebApproval) (fetch.WebCapture, error)
}

type webCrawlEvent struct {
	Entry           frontier.WebEntry      `json:"entry"`
	Capture         fetch.WebCapture       `json:"capture"`
	Links           []frontier.WebDecision `json:"links"`
	DuplicateOf     string                 `json:"duplicate_of,omitempty"`
	NavigationError string                 `json:"navigation_error,omitempty"`
	Error           string                 `json:"error,omitempty"`
}

type webCrawlReport struct {
	Version       string              `json:"version"`
	ParserVersion string              `json:"parser_version"`
	InputRef      string              `json:"input_ref"`
	Status        string              `json:"status"`
	StopReason    string              `json:"stop_reason"`
	StartedAt     time.Time           `json:"started_at"`
	CompletedAt   time.Time           `json:"completed_at"`
	Events        []webCrawlEvent     `json:"events"`
	Pending       []frontier.WebEntry `json:"pending"`
	AvailableAt   *time.Time          `json:"available_at,omitempty"`
}

func captureWebCrawl(ctx context.Context, path, budget string, cfg bootstrap, store *platform.ArtifactStore, out io.Writer) error {
	var input webInput
	snapshot, err := readJSON(path, &input, 1<<20)
	if err != nil {
		return err
	}
	queue, err := validateWebCrawlInput(input)
	if err != nil {
		return err
	}
	a, err := store.Put(bytes.NewReader(snapshot), 1<<20)
	if err != nil {
		return err
	}
	client, conn, err := newClientWithWebLimit(ctx, budget, cfg, store, 8, input.RefreshUTC)
	if err != nil {
		return err
	}
	defer conn.Close(context.Background())
	defer client.Close()
	report, crawlErr := crawlWeb(ctx, input, a.Ref(), queue, client, store)
	if err := encodeCycleOutput(out, report); err != nil {
		return err
	}
	return crawlErr
}

func validateWebCrawlInput(input webInput) (*frontier.WebQueue, error) {
	day, err := time.Parse("2006-01-02", input.RefreshUTC)
	if input.Version != "web-crawl-input-v1" || input.MaxPages != 8 || err != nil || day.Format("2006-01-02") != input.RefreshUTC || input.RefreshUTC > time.Now().UTC().Format("2006-01-02") {
		return nil, errors.New("web crawl requires v1 input, eight-page baseline and frozen nonfuture refresh_utc")
	}
	return frontier.NewWeb(input.URL, input.Approval)
}

func interpretWebPage(entry frontier.WebEntry, captured fetch.WebCapture, queue *frontier.WebQueue, store *platform.ArtifactStore, seenContent map[string]string) (webCrawlEvent, bool, error) {
	e := webCrawlEvent{Entry: entry, Capture: captured, Links: []frontier.WebDecision{}}
	limited := false
	capture := captured.Capture
	for _, hop := range capture.Hops {
		if err := queue.Observe(hop.URL); err != nil {
			e.NavigationError = err.Error()
			limited = true
		}
	}
	if e.NavigationError == "" {
		if prior, duplicate := seenContent[capture.Artifact.SHA256]; duplicate {
			e.DuplicateOf = prior
		} else {
			seenContent[capture.Artifact.SHA256] = entry.URL
			if capture.MIMEType == "text/html" || capture.MIMEType == "application/xhtml+xml" {
				body, err := store.Read(capture.Artifact.SHA256, 2<<20)
				if err != nil {
					e.Error = err.Error()
					return e, limited, err
				}
				e.Links, err = queue.Expand(entry, capture.SourceURL, capture.Artifact.Ref(), body)
				if err != nil {
					e.NavigationError = err.Error()
					limited = true
				}
			}
		}
	}
	for _, decision := range e.Links {
		if decision.Reason == "frontier_capacity" {
			limited = true
		}
	}
	return e, limited, nil
}

func crawlWeb(ctx context.Context, input webInput, inputRef string, queue *frontier.WebQueue, client webPageGetter, store *platform.ArtifactStore) (webCrawlReport, error) {
	r := webCrawlReport{Version: "web-crawl-run-v1", ParserVersion: frontier.WebParserVersion, InputRef: inputRef, Status: "completed", StopReason: "frontier_empty", StartedAt: time.Now().UTC(), Events: []webCrawlEvent{}}
	seenContent := map[string]string{}
	attempts := 0
	var runErr error
	limited := false
	for len(r.Events) < 8 && attempts < 8 {
		if err := ctx.Err(); err != nil {
			r.Status, r.StopReason, runErr = "failed", "cancelled", err
			break
		}
		entry, ok := queue.Pop()
		if !ok {
			break
		}
		captured, err := client.GetPage(ctx, entry.URL, input.Approval)
		e := webCrawlEvent{Entry: entry, Capture: captured, Links: []frontier.WebDecision{}}
		attempts += len(captured.DomainAttempts)
		if err != nil {
			e.Error = err.Error()
			r.Status, r.AvailableAt = webFailure(err)
			r.StopReason, runErr = "capture_error", err
			r.Events = append(r.Events, e)
			break // Never try another page to overcome an actual site error.
		}
		var pageLimited bool
		e, pageLimited, err = interpretWebPage(entry, captured, queue, store, seenContent)
		limited = limited || pageLimited
		if err != nil {
			r.Status, r.StopReason, runErr = "failed", "artifact_read_error", err
		}
		r.Events = append(r.Events, e)
		if runErr != nil {
			break
		}
	}
	r.Pending = queue.Pending()
	if runErr == nil {
		if len(r.Pending) > 0 {
			r.Status, r.StopReason = "bounded", "eight_attempt_baseline"
		} else if limited {
			r.Status, r.StopReason = "bounded", "navigation_limit"
		}
	}
	r.CompletedAt = time.Now().UTC()
	return r, runErr
}
