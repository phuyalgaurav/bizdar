package main

import (
	"context"
	"errors"
	"os"
	"reflect"
	"runtime"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type webCheckpoint struct {
	Version      string               `json:"version"`
	InputRef     string               `json:"input_ref"`
	MissionID    string               `json:"mission_id"`
	MissionHash  string               `json:"mission_sha256"`
	BudgetID     string               `json:"budget_id"`
	RecipeHash   string               `json:"recipe_sha256"`
	StartedAt    time.Time            `json:"started_at"`
	Frontier     frontier.WebSnapshot `json:"frontier"`
	EventRefs    []string             `json:"event_refs"`
	Attempts     int                  `json:"committed_attempts"`
	Limited      bool                 `json:"navigation_limited"`
	HostSchedule map[string]time.Time `json:"host_schedule"`
}

type webCheckpointResult struct {
	Version           string `json:"version"`
	CheckpointRef     string `json:"checkpoint_ref"`
	CommittedStateRef string `json:"committed_frontier_ref"`
	EventRef          string `json:"event_ref"`
	NextRef           string `json:"next_checkpoint_ref,omitempty"`
	FinalReportRef    string `json:"final_report_ref,omitempty"`
	Pages             int    `json:"pages"`
	Attempts          int    `json:"committed_attempts"`
	Pending           int    `json:"pending"`
	Status            string `json:"status"`
	StopReason        string `json:"stop_reason"`
}

func webRecipe(store *platform.ArtifactStore) (platform.Artifact, error) {
	digest, err := acquisitionBinaryHash()
	if err != nil {
		return platform.Artifact{}, err
	}
	return putJSON(store, map[string]any{"version": "static-web-recipe-v1", "binary_sha256": digest, "go": runtime.Version(), "parser_version": frontier.WebParserVersion,
		"max_pages": 8, "max_body_bytes": 2 << 20, "timeout_seconds": 15, "min_host_interval_seconds": 2, "robots_policy": "not-enforced-user-instruction-v1"}, 1<<20)
}

func validateWebCapture(input webInput, entry frontier.WebEntry, captured fetch.WebCapture) error {
	c := captured.Capture
	if captured.Version != "public-web-capture-v2" || captured.RobotsPolicy != "not-enforced-user-instruction-v1" || c.RequestedURL != entry.URL || c.CapturedAt.IsZero() ||
		len(c.Hops) < 1 || len(c.Hops) > 4 || len(captured.DomainAttempts) != len(c.Hops) || c.Artifact.ByteCount < 0 || c.Artifact.ByteCount > 2<<20 ||
		(c.MIMEType != "text/html" && c.MIMEType != "application/xhtml+xml" && c.MIMEType != "text/plain") {
		return errors.New("invalid committed web capture")
	}
	domain, err := fetch.WebDomain(input.URL)
	if err != nil {
		return err
	}
	origins := map[string]bool{}
	for _, origin := range input.Approval.Origins {
		origins[origin] = true
	}
	zero := strings.Repeat("0", 64)
	ids := map[string]bool{}
	ordinal, totalBytes := 0, int64(0)
	priorScheme := ""
	for n, hop := range c.Hops {
		u, err := fetch.ParseURL(hop.URL)
		if err != nil || !origins[frontier.Origin(hop.URL)] || priorScheme == "https" && u.Scheme == "http" || hop.PolicyRule != input.Approval.Rule || hop.BodyBytes < 0 || hop.BodyBytes > 2<<20 {
			return errors.New("invalid committed web hop")
		}
		priorScheme = u.Scheme
		if _, err := platform.JobFingerprint("evidence_capture", c.Artifact.Ref(), c.Artifact.SHA256, zero, hop.ReservationID, ""); err != nil || hop.ReservationID == "" || ids[hop.ReservationID] {
			return errors.New("invalid committed web reservation")
		}
		ids[hop.ReservationID] = true
		a := captured.DomainAttempts[n]
		if a.Version != "domain-page-attempt-v1" || a.Domain != domain || a.RefreshUTC != input.RefreshUTC || a.Ceiling != 8 || a.Ordinal <= ordinal || a.Ordinal > 8 || a.ReservationID != hop.ReservationID {
			return errors.New("invalid committed web attempt receipt")
		}
		ordinal = a.Ordinal
		totalBytes += hop.BodyBytes
		if n < len(c.Hops)-1 && hop.Status != 301 && hop.Status != 302 && hop.Status != 303 && hop.Status != 307 && hop.Status != 308 {
			return errors.New("invalid committed web redirect status")
		}
	}
	if c.Hops[0].URL != entry.URL || c.Hops[len(c.Hops)-1].URL != c.SourceURL || c.Hops[len(c.Hops)-1].Status != 200 || totalBytes > 2<<20 || c.Hops[len(c.Hops)-1].BodyBytes != c.Artifact.ByteCount {
		return errors.New("committed web capture lineage/body mismatch")
	}
	return nil
}

func webCheckpointJob(store *platform.ArtifactStore, state webCheckpoint) (platform.Job, error) {
	a, err := putJSON(store, state, checkpointLimit)
	if err != nil {
		return platform.Job{}, err
	}
	fingerprint, err := platform.JobFingerprint("evidence_capture", a.Ref(), a.SHA256, state.RecipeHash, "", state.MissionID)
	if err != nil {
		return platform.Job{}, err
	}
	id, err := randomID()
	if err != nil {
		return platform.Job{}, err
	}
	available := time.Now().UTC()
	if len(state.Frontier.Pending) > 0 {
		u, err := fetch.ParseURL(state.Frontier.Pending[0].URL)
		if err != nil {
			return platform.Job{}, err
		}
		if due := state.HostSchedule[u.Hostname()]; due.After(available) {
			available = due
		}
	}
	mission := state.MissionID
	return platform.Job{SchemaVersion: "1.0", JobID: id, JobType: "evidence_capture", InputFingerprint: fingerprint, PayloadRef: a.Ref(), AvailableAt: available, MissionID: &mission, Extensions: map[string]any{}}, nil
}

func seedWebCycle(ctx context.Context, inputPath, missionID, budgetID, missionPath string, conn *pgx.Conn, store *platform.ArtifactStore) (string, error) {
	var input webInput
	raw, err := readJSON(inputPath, &input, 1<<20)
	if err != nil {
		return "", err
	}
	q, err := validateWebCrawlInput(input)
	if err != nil {
		return "", err
	}
	zero := strings.Repeat("0", 64)
	if missionID == "" || budgetID == "" {
		return "", errors.New("web cycle requires mission and budget UUIDs")
	}
	if _, err := platform.JobFingerprint("evidence_capture", "urn:sha256:"+zero, zero, zero, budgetID, missionID); err != nil {
		return "", err
	}
	missionID, budgetID = strings.ToLower(missionID), strings.ToLower(budgetID)
	missionHash, err := registerCatalogMission(ctx, conn, missionID, missionPath, store)
	if err != nil {
		return "", err
	}
	a, err := store.Put(strings.NewReader(string(raw)), 1<<20)
	if err != nil {
		return "", err
	}
	recipe, err := webRecipe(store)
	if err != nil {
		return "", err
	}
	state := webCheckpoint{Version: "web-checkpoint-v1", InputRef: a.Ref(), MissionID: missionID, MissionHash: missionHash, BudgetID: budgetID, RecipeHash: recipe.SHA256,
		Frontier: q.Snapshot(), EventRefs: []string{}, HostSchedule: map[string]time.Time{}}
	job, err := webCheckpointJob(store, state)
	if err != nil {
		return "", err
	}
	queue, err := platform.NewQueue(conn)
	if err != nil {
		return "", err
	}
	return queue.Enqueue(ctx, job, 3)
}

// Restore the exact committed prefix from raw captures. The redundant snapshot
// is checked against replay, so forged/missing dedup or trap history cannot reset it.
func restoreWebCheckpoint(state webCheckpoint, store *platform.ArtifactStore) (webInput, *frontier.WebQueue, map[string]string, []webCrawlEvent, error) {
	var input webInput
	if err := readRef(store, state.InputRef, 1<<20, &input); err != nil {
		return input, nil, nil, nil, err
	}
	q, err := validateWebCrawlInput(input)
	if err != nil {
		return input, nil, nil, nil, err
	}
	if state.Version != "web-checkpoint-v1" || len(state.EventRefs) >= 8 || state.Attempts < 0 || state.Attempts >= 8 || len(state.HostSchedule) > 20 || len(state.EventRefs) > 0 && state.StartedAt.IsZero() {
		return input, nil, nil, nil, errors.New("invalid resumable web checkpoint bounds")
	}
	if _, err := frontier.RestoreWeb(state.Frontier, input.Approval); err != nil {
		return input, nil, nil, nil, err
	}
	seen := map[string]string{}
	events := []webCrawlEvent{}
	attempts, lastOrdinal, limited := 0, 0, false
	for _, ref := range state.EventRefs {
		var saved webCrawlEvent
		if err := readRef(store, ref, 8<<20, &saved); err != nil {
			return input, nil, nil, nil, err
		}
		entry, ok := q.Pop()
		if !ok || entry != saved.Entry || saved.Error != "" || saved.Capture.Capture.RequestedURL != entry.URL {
			return input, nil, nil, nil, errors.New("web checkpoint changed committed selection")
		}
		if err := validateWebCapture(input, entry, saved.Capture); err != nil {
			return input, nil, nil, nil, err
		}
		for _, attempt := range saved.Capture.DomainAttempts {
			if attempt.Ordinal <= lastOrdinal {
				return input, nil, nil, nil, errors.New("web checkpoint reused an attempt ordinal")
			}
			lastOrdinal = attempt.Ordinal
		}
		body, err := store.Read(saved.Capture.Capture.Artifact.SHA256, 2<<20)
		if err != nil || int64(len(body)) != saved.Capture.Capture.Artifact.ByteCount {
			return input, nil, nil, nil, errors.New("web checkpoint capture missing or changed")
		}
		event, pageLimited, err := interpretWebPage(entry, saved.Capture, q, store, seen)
		if err != nil || !reflect.DeepEqual(event, saved) {
			return input, nil, nil, nil, errors.New("web checkpoint interpretation mismatch")
		}
		attempts += len(saved.Capture.DomainAttempts)
		limited = limited || pageLimited
		events = append(events, saved)
	}
	if attempts != state.Attempts || limited != state.Limited || !reflect.DeepEqual(q.Snapshot(), state.Frontier) || len(q.Pending()) == 0 || len(events) == 0 && !state.StartedAt.IsZero() {
		return input, nil, nil, nil, errors.New("web checkpoint frontier/history mismatch")
	}
	return input, q, seen, events, nil
}

func advanceWebCheckpoint(ctx context.Context, state webCheckpoint, client webPageGetter, store *platform.ArtifactStore) (webCheckpoint, webCheckpointResult, error) {
	input, q, seen, events, err := restoreWebCheckpoint(state, store)
	if err != nil {
		return state, webCheckpointResult{}, err
	}
	entry, _ := q.Pop()
	if state.StartedAt.IsZero() {
		state.StartedAt = time.Now().UTC()
	}
	captured, captureErr := client.GetPage(ctx, entry.URL, input.Approval)
	var delay *fetch.AdmissionDelay
	if errors.As(captureErr, &delay) || errors.Is(captureErr, fetch.ErrBudgetSettlement) || errors.Is(captureErr, fetch.ErrArtifactCapture) || errors.Is(captureErr, fetch.ErrAdmissionStore) {
		return state, webCheckpointResult{}, captureErr
	}
	if ctx.Err() != nil {
		return state, webCheckpointResult{}, ctx.Err()
	}
	if captureErr != nil && strings.HasPrefix(captureErr.Error(), "budget admission:") {
		return state, webCheckpointResult{}, errors.New("web_budget_unavailable")
	}
	e := webCrawlEvent{Entry: entry, Capture: captured, Links: []frontier.WebDecision{}}
	status, stop := "continuing", "checkpoint_committed"
	var availableAt *time.Time
	if captureErr != nil {
		e.Error = captureErr.Error()
		status, availableAt = webFailure(captureErr)
		stop = "capture_error"
	} else {
		if err := validateWebCapture(input, entry, captured); err != nil {
			return state, webCheckpointResult{}, err
		}
		if len(events) > 0 {
			prior := events[len(events)-1].Capture.DomainAttempts
			if captured.DomainAttempts[0].Ordinal <= prior[len(prior)-1].Ordinal {
				return state, webCheckpointResult{}, errors.New("web domain ordinal rolled back between checkpoints")
			}
		}
		var limited bool
		e, limited, err = interpretWebPage(entry, captured, q, store, seen)
		if err != nil {
			return state, webCheckpointResult{}, err
		}
		state.Limited = state.Limited || limited
	}
	state.Attempts += len(captured.DomainAttempts)
	artifact, err := putJSON(store, e, 8<<20)
	if err != nil {
		return state, webCheckpointResult{}, err
	}
	state.EventRefs = append(append([]string{}, state.EventRefs...), artifact.Ref())
	state.Frontier = q.Snapshot()
	result := webCheckpointResult{Version: "web-checkpoint-result-v1", EventRef: artifact.Ref(), Pages: len(state.EventRefs), Attempts: state.Attempts, Pending: len(state.Frontier.Pending), Status: status, StopReason: stop}
	if captureErr != nil || result.Pending == 0 || result.Pages >= 8 || state.Attempts >= 8 {
		if captureErr == nil {
			status, stop = "completed", "frontier_empty"
			if result.Pending > 0 {
				status, stop = "bounded", "eight_attempt_baseline"
			} else if state.Limited {
				status, stop = "bounded", "navigation_limit"
			}
		}
		r := webCrawlReport{Version: "web-crawl-run-v1", ParserVersion: frontier.WebParserVersion, InputRef: state.InputRef, Status: status, StopReason: stop, StartedAt: state.StartedAt,
			CompletedAt: time.Now().UTC(), Events: append(events, e), Pending: q.Pending(), AvailableAt: availableAt}
		final, err := putJSON(store, r, 32<<20)
		if err != nil {
			return state, result, err
		}
		result.FinalReportRef, result.Status, result.StopReason = final.Ref(), status, stop
	}
	return state, result, nil
}

func workWebOnce(ctx context.Context, conn *pgx.Conn, store *platform.ArtifactStore) (*webCheckpointResult, error) {
	queue, err := platform.NewQueue(conn)
	if err != nil {
		return nil, err
	}
	job, err := queue.Claim(ctx, "acquisition-web", 120, []string{"evidence_capture"})
	if err != nil || job == nil {
		return nil, err
	}
	result, err := handleWebClaim(ctx, conn, store, queue, job)
	if err == nil || errors.Is(err, platform.ErrStaleLease) {
		return result, err
	}
	retryable := errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) || errors.Is(err, fetch.ErrBudgetSettlement) || errors.Is(err, fetch.ErrArtifactCapture) || errors.Is(err, fetch.ErrAdmissionStore) || strings.Contains(err.Error(), "web_budget_unavailable")
	var pathError *os.PathError
	var databaseError *pgconn.PgError
	if errors.As(err, &pathError) || errors.As(err, &databaseError) && (databaseError.Code == "40001" || databaseError.Code == "40P01" || databaseError.Code == "55P03" || databaseError.Code == "57014") {
		retryable = true
	}
	available := time.Now().UTC().Add(time.Minute)
	var delay *fetch.AdmissionDelay
	if errors.As(err, &delay) {
		retryable, available = true, delay.Until
	}
	failureCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	return nil, errors.Join(err, queue.Fail(failureCtx, job.JobID, job.LeaseToken, "web_checkpoint_failure", retryable, available))
}

func handleWebClaim(ctx context.Context, conn *pgx.Conn, store *platform.ArtifactStore, queue *platform.Queue, job *platform.ClaimedJob) (*webCheckpointResult, error) {
	var state webCheckpoint
	if err := readRef(store, job.PayloadRef, checkpointLimit, &state); err != nil {
		return nil, err
	}
	recipe, err := webRecipe(store)
	if err != nil {
		return nil, err
	}
	fingerprint, err := platform.JobFingerprint("evidence_capture", job.PayloadRef, strings.TrimPrefix(job.PayloadRef, "urn:sha256:"), recipe.SHA256, "", state.MissionID)
	if err != nil || fingerprint != job.InputFingerprint || state.RecipeHash != recipe.SHA256 || job.JobType != "evidence_capture" || job.MissionID == nil || *job.MissionID != state.MissionID || job.EntityID != nil {
		return nil, errors.New("web checkpoint fingerprint/recipe/scope mismatch")
	}
	if _, err := platform.JobFingerprint("evidence_capture", job.PayloadRef, strings.TrimPrefix(job.PayloadRef, "urn:sha256:"), recipe.SHA256, state.BudgetID, state.MissionID); err != nil || state.BudgetID == "" {
		return nil, errors.New("invalid frozen web budget UUID")
	}
	mission, err := store.Read(state.MissionHash, 1<<20)
	if err != nil {
		return nil, err
	}
	var matches bool
	if err := conn.QueryRow(ctx, "SELECT config_hash=$2 AND config=$3::jsonb FROM discovery_missions WHERE id=$1", state.MissionID, state.MissionHash, mission).Scan(&matches); err != nil {
		return nil, err
	}
	if !matches {
		return nil, errors.New("frozen web mission was changed or unavailable")
	}
	input, _, _, _, err := restoreWebCheckpoint(state, store)
	if err != nil {
		return nil, err
	}
	ledger, err := platform.NewBudgetLedger(conn)
	if err != nil {
		return nil, err
	}
	client, err := fetch.New(fetch.Config{BudgetID: state.BudgetID, MaxBodyBytes: 2 << 20, Timeout: 15 * time.Second, MinHostInterval: 2 * time.Second, Concurrency: 8,
		WebPageLimit: 8, WebRefreshUTC: input.RefreshUTC, SharedStateDir: egressStateDir(), Observe: observeTransfer}, ledger, store)
	if err != nil {
		return nil, err
	}
	defer client.Close()
	if err := client.RestoreHostSchedule(state.HostSchedule); err != nil {
		return nil, err
	}
	if _, err := queue.Heartbeat(ctx, job.JobID, job.LeaseToken, 120); err != nil {
		return nil, err
	}
	next, result, err := advanceWebCheckpoint(ctx, state, client, store)
	if err != nil {
		return nil, err
	}
	next.HostSchedule = client.HostSchedule()
	committed, err := putJSON(store, next, checkpointLimit)
	if err != nil {
		return nil, err
	}
	result.CheckpointRef, result.CommittedStateRef = job.PayloadRef, committed.Ref()
	followups := []platform.Job{}
	if result.FinalReportRef == "" {
		job, err := webCheckpointJob(store, next)
		if err != nil {
			return nil, err
		}
		result.NextRef = job.PayloadRef
		followups = append(followups, job)
	}
	a, err := putJSON(store, result, 1<<20)
	if err != nil {
		return nil, err
	}
	if err := queue.Finish(ctx, job.JobID, job.LeaseToken, a.Ref(), followups); err != nil {
		return nil, err
	}
	return &result, nil
}
