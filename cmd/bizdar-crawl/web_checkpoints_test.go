package main

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

func webState(t *testing.T) (webCheckpoint, webInput, *platform.ArtifactStore) {
	t.Helper()
	input, q, store := syntheticWebCrawl(t)
	a, err := putJSON(store, input, 1<<20)
	if err != nil {
		t.Fatal(err)
	}
	recipe, err := webRecipe(store)
	if err != nil {
		t.Fatal(err)
	}
	state := webCheckpoint{Version: "web-checkpoint-v1", InputRef: a.Ref(), MissionID: "70000000-0000-4000-8000-000000000001", BudgetID: "70000000-0000-4000-8000-000000000002", RecipeHash: recipe.SHA256, Frontier: q.Snapshot(), EventRefs: []string{}, HostSchedule: map[string]time.Time{}}
	return state, input, store
}

func checkpointPage(t *testing.T, store *platform.ArtifactStore, input webInput, raw, body string, ordinal int) fetch.WebCapture {
	t.Helper()
	page := syntheticWebPage(t, store, raw, body)
	id, err := randomID()
	if err != nil {
		t.Fatal(err)
	}
	page.Capture.Hops[0].ReservationID = id
	page.Capture.Hops[0].PolicyRule = input.Approval.Rule
	page.Capture.Hops[0].BodyBytes = page.Capture.Artifact.ByteCount
	page.DomainAttempts = []fetch.DomainAttempt{{Version: "domain-page-attempt-v1", Domain: "example.com", RefreshUTC: input.RefreshUTC, Ceiling: 8, Ordinal: ordinal, ReservationID: id}}
	return page
}

func TestWebCheckpointResumesWithoutRepeatingCommittedPageAndBodyDedup(t *testing.T) {
	state, input, store := webState(t)
	called := []string{}
	client := webGetterFunc(func(_ context.Context, raw string, _ fetch.WebApproval) (fetch.WebCapture, error) {
		called = append(called, raw)
		body := "<html>same content</html>"
		if raw == input.URL {
			body = `<a href="/about">About</a><a href="/contact">Contact</a>`
		}
		return checkpointPage(t, store, input, raw, body, len(called)), nil
	})
	var result webCheckpointResult
	for n := 1; n <= 3; n++ {
		next, r, err := advanceWebCheckpoint(context.Background(), state, client, store)
		if err != nil || len(next.EventRefs) != n || r.Pages != n {
			t.Fatal("advance failed", r, err)
		}
		wire, _ := json.Marshal(next)
		if err := exactJSON(wire, &state); err != nil {
			t.Fatal(err)
		}
		result = r
	}
	var report webCrawlReport
	if err := readRef(store, result.FinalReportRef, 32<<20, &report); err != nil || report.Status != "completed" || len(report.Events) != 3 || report.Events[2].DuplicateOf != "https://example.com/contact" {
		t.Fatal("lost capture/dedup history", report, err)
	}
	if !reflect.DeepEqual(called, []string{input.URL, "https://example.com/contact", "https://example.com/about"}) {
		t.Fatal("repeated committed page", called)
	}
}

func TestWebCheckpointRejectsChangedFrontierEventAndReceiptHistory(t *testing.T) {
	state, input, store := webState(t)
	client := webGetterFunc(func(_ context.Context, raw string, _ fetch.WebApproval) (fetch.WebCapture, error) {
		return checkpointPage(t, store, input, raw, `<a href="/contact">Contact</a>`, 1), nil
	})
	state, _, err := advanceWebCheckpoint(context.Background(), state, client, store)
	if err != nil {
		t.Fatal(err)
	}
	for _, kind := range []string{"count", "limited", "seen", "pending", "event_ref", "interpretation", "receipt", "url", "zero_reservation", "status", "body_count", "parser"} {
		t.Run(kind, func(t *testing.T) {
			wire, _ := json.Marshal(state)
			var changed webCheckpoint
			exactJSON(wire, &changed)
			var event webCrawlEvent
			readRef(store, changed.EventRefs[0], 8<<20, &event)
			switch kind {
			case "count":
				changed.Attempts = 0
			case "limited":
				changed.Limited = true
			case "seen":
				changed.Frontier.Seen = changed.Frontier.Seen[:1]
			case "pending":
				changed.Frontier.Pending = nil
			case "event_ref":
				changed.EventRefs[0] = "urn:sha256:" + strings.Repeat("0", 64)
			case "interpretation":
				event.Links[0].Reason = "duplicate_url"
			case "receipt":
				event.Capture.DomainAttempts[0].Ordinal = 0
			case "url":
				event.Capture.Capture.SourceURL = "https://other.example.com/"
			case "zero_reservation":
				event.Capture.Capture.Hops[0].ReservationID = ""
				event.Capture.DomainAttempts[0].ReservationID = ""
			case "status":
				event.Capture.Capture.Hops[0].Status = 403
			case "body_count":
				event.Capture.Capture.Artifact.ByteCount++
			case "parser":
				changed.Frontier.ParserVersion = "changed"
			}
			if kind == "interpretation" || kind == "receipt" || kind == "url" || kind == "zero_reservation" || kind == "status" || kind == "body_count" {
				a, err := putJSON(store, event, 8<<20)
				if err != nil {
					t.Fatal(err)
				}
				changed.EventRefs[0] = a.Ref()
			}
			if _, _, _, _, err := restoreWebCheckpoint(changed, store); err == nil {
				t.Fatal("changed history accepted")
			}
		})
	}
}

func TestWebCheckpointUnsentDeferAndBudgetFailureCannotCommitSelection(t *testing.T) {
	for _, failure := range []error{&fetch.AdmissionDelay{Until: time.Now().Add(time.Hour)}, errors.New("budget admission: unavailable"), fetch.ErrBudgetSettlement, fetch.ErrArtifactCapture, fetch.ErrAdmissionStore} {
		state, _, store := webState(t)
		client := webGetterFunc(func(context.Context, string, fetch.WebApproval) (fetch.WebCapture, error) {
			return fetch.WebCapture{}, failure
		})
		next, result, err := advanceWebCheckpoint(context.Background(), state, client, store)
		if err == nil || result.EventRef != "" || len(next.EventRefs) != 0 || !reflect.DeepEqual(next.Frontier, state.Frontier) {
			t.Fatal("unsent/failing local work became completed web page", next, result, err)
		}
	}
}

func TestWebCheckpointActualErrorEndsSiteAndJobIdentityIsStable(t *testing.T) {
	state, _, store := webState(t)
	one, err := webCheckpointJob(store, state)
	if err != nil {
		t.Fatal(err)
	}
	two, _ := webCheckpointJob(store, state)
	if one.PayloadRef != two.PayloadRef || one.InputFingerprint != two.InputFingerprint || one.JobID == two.JobID || one.JobType != "evidence_capture" {
		t.Fatal("unstable shared job identity")
	}
	client := webGetterFunc(func(context.Context, string, fetch.WebApproval) (fetch.WebCapture, error) {
		return fetch.WebCapture{}, &fetch.HTTPStatusError{Kind: "business_html", Status: 403}
	})
	_, result, err := advanceWebCheckpoint(context.Background(), state, client, store)
	if err != nil || result.Status != "blocked" || result.FinalReportRef == "" || result.NextRef != "" {
		t.Fatal("actual site block retried or hidden", result, err)
	}
}
