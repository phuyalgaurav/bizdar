package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type webInput struct {
	Version    string            `json:"version"`
	URL        string            `json:"url"`
	MaxPages   int               `json:"max_pages,omitempty"`
	RefreshUTC string            `json:"refresh_utc,omitempty"`
	Approval   fetch.WebApproval `json:"approval"`
}
type webReport struct {
	Version     string           `json:"version"`
	Status      string           `json:"status"`
	InputRef    string           `json:"input_ref"`
	Capture     fetch.WebCapture `json:"capture"`
	Error       string           `json:"error,omitempty"`
	AvailableAt *time.Time       `json:"available_at,omitempty"`
}

func captureWebInput(ctx context.Context, path, budget string, cfg bootstrap, store *platform.ArtifactStore, out io.Writer) error {
	var input webInput
	snapshot, err := readJSON(path, &input, 1<<20)
	if err != nil {
		return err
	}
	maxPages := 8
	switch input.Version {
	case "web-capture-input-v1":
		if input.MaxPages != 0 || input.RefreshUTC != "" {
			return errors.New("max_pages/refresh_utc require web-capture-input-v2")
		}
	case "web-capture-input-v2":
		if input.MaxPages != 8 && input.MaxPages != 20 && input.MaxPages != 50 {
			return errors.New("max_pages must be 8, 20 or 50")
		}
		refresh, err := time.Parse("2006-01-02", input.RefreshUTC)
		if err != nil || refresh.Format("2006-01-02") != input.RefreshUTC || input.RefreshUTC > time.Now().UTC().Format("2006-01-02") {
			return errors.New("invalid frozen refresh_utc")
		}
		maxPages = input.MaxPages
	default:
		return errors.New("unsupported web capture input")
	}
	if _, err = fetch.ParseURL(input.URL); err != nil {
		return err
	}
	if err = input.Approval.Validate(); err != nil {
		return err
	}
	artifact, err := store.Put(bytes.NewReader(snapshot), 1<<20)
	if err != nil {
		return err
	}
	client, conn, err := newClientWithWebLimit(ctx, budget, cfg, store, maxPages, input.RefreshUTC)
	if err != nil {
		return err
	}
	defer conn.Close(context.Background())
	defer client.Close()
	captured, captureErr := client.GetPage(ctx, input.URL, input.Approval)
	report := webReport{Version: "web-capture-run-v2", Status: "captured", InputRef: artifact.Ref(), Capture: captured}
	if captureErr != nil {
		report.Status, report.AvailableAt = webFailure(captureErr)
		report.Error = captureErr.Error()
	}
	if err := encodeCycleOutput(out, report); err != nil {
		return err
	}
	return captureErr
}

func webFailure(err error) (string, *time.Time) {
	var exhausted *fetch.DomainLimitError
	var delayed *fetch.AdmissionDelay
	var status *fetch.HTTPStatusError
	switch {
	case errors.As(err, &exhausted):
		next := exhausted.NextRefresh()
		return "exhausted", &next
	case errors.As(err, &delayed):
		return "deferred", &delayed.Until
	case errors.As(err, &status):
		switch status.Status {
		case 401, 403, 407:
			return "blocked", nil
		case 429, 503:
			return "deferred", &status.RetryAt
		}
	case errors.Is(err, fetch.ErrPolicy), errors.Is(err, fetch.ErrDestination):
		return "blocked", nil
	}
	return "failed", nil
}
