package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"runtime"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/phuyalgaurav/bizdar/internal/catalogs"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

const checkpointVersion = "catalog-checkpoint-v1"
const cycleResultVersion = "catalog-cycle-result-v1"
const checkpointLimit = 8 << 20

type catalogCheckpoint struct {
	Version       string               `json:"version"`
	Cycle         string               `json:"cycle"`
	MissionID     string               `json:"mission_id"`
	BudgetID      string               `json:"budget_id"`
	BootstrapHash string               `json:"bootstrap_sha256"`
	MissionHash   string               `json:"mission_sha256"`
	RecipeHash    string               `json:"recipe_sha256"`
	ParserVersion string               `json:"parser_version"`
	MaxProbes     int                  `json:"max_probes"`
	StartedAt     time.Time            `json:"started_at"`
	Frontier      frontier.Snapshot    `json:"frontier"`
	EventRefs     []string             `json:"event_refs"`
	HostSchedule  map[string]time.Time `json:"host_schedule"`
}

type catalogCycleResult struct {
	Version           string `json:"version"`
	Cycle             string `json:"cycle"`
	CheckpointRef     string `json:"checkpoint_ref"`
	CommittedStateRef string `json:"committed_frontier_ref"`
	NextRef           string `json:"next_checkpoint_ref,omitempty"`
	EventRef          string `json:"event_ref,omitempty"`
	FinalReportRef    string `json:"final_report_ref,omitempty"`
	Probes            int    `json:"probes"`
	Pending           int    `json:"pending"`
	StopReason        string `json:"stop_reason"`
}

type acquisitionMission struct {
	Version        string   `json:"version"`
	Countries      []string `json:"countries"`
	Languages      []string `json:"languages"`
	Services       []string `json:"services"`
	ContactEnabled *bool    `json:"contact_enabled"`
}

func exactJSON(data []byte, target any) error {
	if err := checkSnapshotJSON(data); err != nil {
		return err
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	d.DisallowUnknownFields()
	if err := d.Decode(target); err != nil {
		return err
	}
	if d.Decode(new(any)) != io.EOF {
		return errors.New("trailing acquisition snapshot JSON")
	}
	return nil
}

func checkSnapshotJSON(data []byte) error {
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	tokens := 0
	var walk func(int) error
	walk = func(depth int) error {
		tokens++
		if depth > 64 || tokens > 400000 {
			return errors.New("acquisition snapshot JSON complexity limit")
		}
		token, err := d.Token()
		if err != nil {
			return err
		}
		open, container := token.(json.Delim)
		if !container {
			return nil
		}
		closing := json.Delim(']')
		if open == '{' {
			closing = '}'
			keys := map[string]bool{}
			for d.More() {
				key, err := d.Token()
				if err != nil {
					return err
				}
				name, ok := key.(string)
				if !ok || keys[name] {
					return errors.New("duplicate acquisition snapshot key")
				}
				keys[name] = true
				if err := walk(depth + 1); err != nil {
					return err
				}
			}
		} else if open == '[' {
			for d.More() {
				if err := walk(depth + 1); err != nil {
					return err
				}
			}
		} else {
			return errors.New("invalid acquisition snapshot delimiter")
		}
		end, err := d.Token()
		if err != nil {
			return err
		}
		if end != closing {
			return errors.New("mismatched acquisition snapshot delimiter")
		}
		return nil
	}
	if err := walk(0); err != nil {
		return err
	}
	if _, err := d.Token(); err != io.EOF {
		return errors.New("trailing acquisition snapshot JSON")
	}
	return nil
}

func putJSON(store *platform.ArtifactStore, value any, maxBytes int64) (platform.Artifact, error) {
	wire, err := json.Marshal(value)
	if err != nil {
		return platform.Artifact{}, err
	}
	return store.Put(bytes.NewReader(wire), maxBytes)
}

func readRef(store *platform.ArtifactStore, ref string, maxBytes int64, target any) error {
	if !strings.HasPrefix(ref, "urn:sha256:") {
		return errors.New("acquisition requires content-addressed references")
	}
	data, err := store.Read(strings.TrimPrefix(ref, "urn:sha256:"), maxBytes)
	if err != nil {
		return err
	}
	return exactJSON(data, target)
}

func catalogRecipe(store *platform.ArtifactStore) (platform.Artifact, error) {
	// bind to the actual worker executable, including dependencies and build
	// flags. Rebuilds require an explicit new cycle; old jobs cannot silently
	// switch processors. Build with -trimpath for portable identical artifacts.
	digest, err := acquisitionBinaryHash()
	if err != nil {
		return platform.Artifact{}, err
	}
	return putJSON(store, map[string]any{"version": "catalog-processing-recipe-v1", "binary_sha256": digest,
		"go": runtime.Version(), "parser_version": catalogs.ParserVersion, "max_body_bytes": 8 << 20, "timeout_seconds": 30, "min_host_interval_seconds": 2, "frontier_limit": 1000, "link_depth": 4}, 1<<20)
}

func acquisitionBinaryHash() (string, error) {
	executable, err := os.Executable()
	if err != nil {
		return "", err
	}
	file, err := os.Open(executable)
	if err != nil {
		return "", err
	}
	defer file.Close()
	h := sha256.New()
	if _, err := io.Copy(h, file); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func randomID() (string, error) {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	b[6] = b[6]&15 | 64
	b[8] = b[8]&63 | 128
	h := hex.EncodeToString(b[:])
	return h[:8] + "-" + h[8:12] + "-" + h[12:16] + "-" + h[16:20] + "-" + h[20:], nil
}

func checkpointJob(store *platform.ArtifactStore, state catalogCheckpoint) (platform.Job, error) {
	payload, err := putJSON(store, state, checkpointLimit)
	if err != nil {
		return platform.Job{}, err
	}
	fingerprint, err := platform.JobFingerprint("catalog_search", payload.Ref(), payload.SHA256, state.RecipeHash, "", state.MissionID)
	if err != nil {
		return platform.Job{}, err
	}
	id, err := randomID()
	if err != nil {
		return platform.Job{}, err
	}
	mission := state.MissionID
	available := time.Now().UTC()
	if len(state.Frontier.Pending) > 0 {
		u, _ := fetch.ParseURL(state.Frontier.Pending[0].URL)
		if due := state.HostSchedule[u.Hostname()]; due.After(available) {
			available = due
		}
	}
	return platform.Job{SchemaVersion: "1.0", JobID: id, JobType: "catalog_search", InputFingerprint: fingerprint, PayloadRef: payload.Ref(), MissionID: &mission, AvailableAt: available, Extensions: map[string]any{}}, nil
}

func registerCatalogMission(ctx context.Context, conn *pgx.Conn, id, path string, store *platform.ArtifactStore) (string, error) {
	var mission acquisitionMission
	raw, err := readJSON(path, &mission, 1<<20)
	if err != nil {
		return "", err
	}
	if mission.Version != "acquisition-mission-v1" || mission.ContactEnabled == nil || *mission.ContactEnabled || len(mission.Countries) == 0 || len(mission.Countries) > 100 || len(mission.Languages) == 0 || len(mission.Languages) > 20 || len(mission.Services) == 0 || len(mission.Services) > 4 {
		return "", errors.New("invalid acquisition mission")
	}
	for _, c := range mission.Countries {
		if len(c) != 2 || c[0] < 'A' || c[0] > 'Z' || c[1] < 'A' || c[1] > 'Z' {
			return "", errors.New("invalid mission country")
		}
	}
	for _, s := range mission.Services {
		if s != "website_creation" && s != "website_repair" && s != "local_search" && s != "digital_marketing" {
			return "", errors.New("invalid mission service")
		}
	}
	artifact, err := store.Put(bytes.NewReader(raw), 1<<20)
	if err != nil {
		return "", err
	}
	tx, err := conn.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, "INSERT INTO discovery_missions(id,name,config,config_hash) VALUES ($1,$2,$3::jsonb,$4) ON CONFLICT(id) DO NOTHING", id, "Automatic business acquisition", raw, artifact.SHA256); err != nil {
		return "", err
	}
	var matched bool
	if err := tx.QueryRow(ctx, "SELECT config_hash=$2 AND config=$3::jsonb FROM discovery_missions WHERE id=$1", id, artifact.SHA256, raw).Scan(&matched); err != nil {
		return "", err
	}
	if !matched {
		return "", errors.New("mission_id_reused_with_different_config")
	}
	if err := tx.Commit(ctx); err != nil {
		return "", err
	}
	return artifact.SHA256, nil
}

func seedCatalogCycle(ctx context.Context, cfg bootstrap, bootstrapHash, missionID, budgetID, cycle, missionPath string, maxProbes int, conn *pgx.Conn, store *platform.ArtifactStore) (string, error) {
	if strings.TrimSpace(cycle) == "" || len(cycle) > 100 || maxProbes < 1 || maxProbes > 100 || missionID == "" || budgetID == "" {
		return "", errors.New("invalid catalog cycle scope")
	}
	zero := strings.Repeat("0", 64)
	if _, err := platform.JobFingerprint("catalog_search", "urn:sha256:"+zero, zero, zero, budgetID, missionID); err != nil {
		return "", err
	}
	missionID = strings.ToLower(missionID)
	budgetID = strings.ToLower(budgetID)
	missionHash, err := registerCatalogMission(ctx, conn, missionID, missionPath, store)
	if err != nil {
		return "", err
	}
	recipe, err := catalogRecipe(store)
	if err != nil {
		return "", err
	}
	q := frontier.New(1000)
	for _, root := range cfg.Roots {
		for _, u := range root.StartURLs() {
			if _, err := q.Add(frontier.Entry{Root: root, URL: u, Relation: "bootstrap"}); err != nil {
				return "", err
			}
		}
	}
	state := catalogCheckpoint{Version: checkpointVersion, Cycle: cycle, MissionID: missionID, BudgetID: budgetID, BootstrapHash: bootstrapHash, MissionHash: missionHash, RecipeHash: recipe.SHA256,
		ParserVersion: catalogs.ParserVersion, MaxProbes: maxProbes, Frontier: q.Snapshot(), EventRefs: []string{}, HostSchedule: map[string]time.Time{}}
	job, err := checkpointJob(store, state)
	if err != nil {
		return "", err
	}
	queue, err := platform.NewQueue(conn)
	if err != nil {
		return "", err
	}
	return queue.Enqueue(ctx, job, 3)
}

func validateCheckpoint(state catalogCheckpoint, job *platform.ClaimedJob, recipeHash string) (*frontier.Queue, error) {
	if state.Version != checkpointVersion || state.ParserVersion != catalogs.ParserVersion || state.RecipeHash != recipeHash ||
		state.MaxProbes < 1 || state.MaxProbes > 100 || len(state.EventRefs) >= state.MaxProbes || job.MissionID == nil || *job.MissionID != state.MissionID ||
		job.JobType != "catalog_search" || len(state.Cycle) == 0 || len(state.Cycle) > 100 {
		return nil, errors.New("invalid catalog checkpoint identity/recipe")
	}
	digest := strings.TrimPrefix(job.PayloadRef, "urn:sha256:")
	fingerprint, err := platform.JobFingerprint("catalog_search", job.PayloadRef, digest, recipeHash, "", state.MissionID)
	if err != nil || fingerprint != job.InputFingerprint {
		return nil, errors.New("catalog checkpoint fingerprint mismatch")
	}
	return frontier.Restore(state.Frontier)
}

func advanceCatalog(ctx context.Context, state catalogCheckpoint, client capturer, store *platform.ArtifactStore) (catalogCheckpoint, catalogCycleResult, error) {
	q, err := frontier.Restore(state.Frontier)
	if err != nil {
		return state, catalogCycleResult{}, err
	}
	var cfg bootstrap
	if err := readRef(store, "urn:sha256:"+state.BootstrapHash, 1<<20, &cfg); err != nil {
		return state, catalogCycleResult{}, err
	}
	allowed := map[string]fetch.Profile{}
	for _, p := range cfg.Profiles {
		u, err := fetch.ParseURL(p.Origin)
		if err != nil {
			return state, catalogCycleResult{}, err
		}
		allowed[frontier.Origin(u.String())] = p
	}
	if state.StartedAt.IsZero() {
		state.StartedAt = time.Now().UTC()
	}
	entry, ok := q.Pop()
	if !ok {
		return state, catalogCycleResult{}, errors.New("catalog checkpoint has no pending entry")
	}
	e := probeCatalog(ctx, entry, allowed, client, store, q, state.ParserVersion, state.MissionID)
	var admissionDelay *fetch.AdmissionDelay
	if errors.As(e.failure, &admissionDelay) {
		return state, catalogCycleResult{}, e.failure
	}
	if e.localFailure != nil {
		return state, catalogCycleResult{}, e.localFailure
	}
	if errors.Is(e.failure, fetch.ErrBudgetSettlement) || errors.Is(e.failure, fetch.ErrArtifactCapture) || errors.Is(e.failure, fetch.ErrAdmissionStore) {
		return state, catalogCycleResult{}, e.failure
	}
	if ctx.Err() != nil {
		return state, catalogCycleResult{}, ctx.Err()
	}
	if strings.HasPrefix(e.Error, "budget admission:") {
		return state, catalogCycleResult{}, errors.New("catalog_budget_unavailable")
	}
	artifact, err := putJSON(store, e, 16<<20)
	if err != nil {
		return state, catalogCycleResult{}, err
	}
	state.EventRefs = append(append([]string{}, state.EventRefs...), artifact.Ref())
	state.Frontier = q.Snapshot()
	result := catalogCycleResult{Version: cycleResultVersion, Cycle: state.Cycle, EventRef: artifact.Ref(), Probes: len(state.EventRefs), Pending: q.Len(), StopReason: "checkpoint_committed"}
	if q.Len() == 0 || len(state.EventRefs) >= state.MaxProbes {
		r := report{Version: "catalog-run-v1", ParserVersion: state.ParserVersion, Mission: state.MissionID, BootstrapHash: state.BootstrapHash,
			StartedAt: state.StartedAt, CompletedAt: time.Now().UTC(), Events: []event{}, Pending: q.Len(), StopReason: "reachable_frontier_exhausted"}
		if q.Len() > 0 {
			r.StopReason = "metadata_probe_limit"
		}
		for _, ref := range state.EventRefs {
			var saved event
			if err := readRef(store, ref, 16<<20, &saved); err != nil {
				return state, result, err
			}
			r.Events = append(r.Events, saved)
		}
		manifest, err := putJSON(store, r, 32<<20)
		if err != nil {
			return state, result, err
		}
		result.FinalReportRef = manifest.Ref()
		result.StopReason = r.StopReason
	}
	return state, result, nil
}

func workCatalogOnce(ctx context.Context, conn *pgx.Conn, store *platform.ArtifactStore, worker string) (*catalogCycleResult, error) {
	queue, err := platform.NewQueue(conn)
	if err != nil {
		return nil, err
	}
	job, err := queue.Claim(ctx, worker, 120, []string{"catalog_search"})
	if err != nil || job == nil {
		return nil, err
	}
	result, err := handleCatalogClaim(ctx, conn, store, queue, job)
	if err != nil && !errors.Is(err, platform.ErrStaleLease) {
		failureCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		retryable := errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) || errors.Is(err, fetch.ErrBudgetSettlement) || errors.Is(err, fetch.ErrAdmissionStore) || strings.Contains(err.Error(), "catalog_budget_unavailable")
		var pathError *os.PathError
		if errors.As(err, &pathError) {
			retryable = true
		}
		var databaseError *pgconn.PgError
		if errors.As(err, &databaseError) && (databaseError.Code == "40001" || databaseError.Code == "40P01" || databaseError.Code == "55P03" || databaseError.Code == "57014") {
			retryable = true
		}
		available := time.Now().UTC().Add(time.Minute)
		var admissionDelay *fetch.AdmissionDelay
		if errors.As(err, &admissionDelay) {
			retryable = true
			available = admissionDelay.Until
		}
		failErr := queue.Fail(failureCtx, job.JobID, job.LeaseToken, "catalog_checkpoint_failure", retryable, available)
		return nil, errors.Join(err, failErr)
	}
	return result, err
}

func handleCatalogClaim(ctx context.Context, conn *pgx.Conn, store *platform.ArtifactStore, queue *platform.Queue, job *platform.ClaimedJob) (*catalogCycleResult, error) {
	var state catalogCheckpoint
	if err := readRef(store, job.PayloadRef, checkpointLimit, &state); err != nil {
		return nil, err
	}
	recipe, err := catalogRecipe(store)
	if err != nil {
		return nil, err
	}
	if _, err := validateCheckpoint(state, job, recipe.SHA256); err != nil {
		return nil, err
	}
	missionBytes, err := store.Read(state.MissionHash, 1<<20)
	if err != nil {
		return nil, err
	}
	var matches bool
	if err := conn.QueryRow(ctx, "SELECT config_hash=$2 AND config=$3::jsonb FROM discovery_missions WHERE id=$1", state.MissionID, state.MissionHash, missionBytes).Scan(&matches); err != nil {
		return nil, err
	}
	if !matches {
		return nil, errors.New("frozen catalog mission was modified")
	}
	var cfg bootstrap
	if err := readRef(store, "urn:sha256:"+state.BootstrapHash, 1<<20, &cfg); err != nil {
		return nil, err
	}
	ledger, err := platform.NewBudgetLedger(conn)
	if err != nil {
		return nil, err
	}
	client, err := fetch.New(fetch.Config{BudgetID: state.BudgetID, MaxBodyBytes: 8 << 20, Timeout: 30 * time.Second, MinHostInterval: 2 * time.Second, Concurrency: 8, Profiles: cfg.Profiles, Observe: observeTransfer, SharedStateDir: egressStateDir()}, ledger, store)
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
	next, result, err := advanceCatalog(ctx, state, client, store)
	if err != nil {
		return nil, err
	}
	next.HostSchedule = client.HostSchedule()
	next.Frontier = readyFirst(next.Frontier, next.HostSchedule, time.Now().UTC())
	committedState, err := putJSON(store, next, checkpointLimit)
	if err != nil {
		return nil, err
	}
	result.CommittedStateRef = committedState.Ref()
	result.CheckpointRef = job.PayloadRef
	followups := []platform.Job{}
	if result.FinalReportRef == "" {
		followup, err := checkpointJob(store, next)
		if err != nil {
			return nil, err
		}
		result.NextRef = followup.PayloadRef
		followups = append(followups, followup)
	}
	resultArtifact, err := putJSON(store, result, 1<<20)
	if err != nil {
		return nil, err
	}
	if err := queue.Finish(ctx, job.JobID, job.LeaseToken, resultArtifact.Ref(), followups); err != nil {
		return nil, err
	}
	return &result, nil
}

func catalogConnection(ctx context.Context) (*pgx.Conn, error) {
	if os.Getenv("BIZDAR_DATABASE_URL") == "" {
		return nil, errors.New("BIZDAR_DATABASE_URL is required for durable acquisition")
	}
	conn, err := pgx.Connect(ctx, os.Getenv("BIZDAR_DATABASE_URL"))
	if err != nil {
		return nil, errors.New("durable acquisition database connection failed")
	}
	return conn, nil
}

func encodeCycleOutput(out io.Writer, value any) error {
	encoder := json.NewEncoder(out)
	encoder.SetIndent("", "  ")
	return encoder.Encode(value)
}

// Sleeping hosts retain their recorded cooldown while an awake host can run.
func readyFirst(snapshot frontier.Snapshot, schedule map[string]time.Time, now time.Time) frontier.Snapshot {
	if len(snapshot.Pending) < 2 {
		return snapshot
	}
	index := 0
	var earliest time.Time
	for i, entry := range snapshot.Pending {
		u, _ := fetch.ParseURL(entry.URL)
		due := schedule[u.Hostname()]
		if !due.After(now) {
			index = i
			break
		}
		if earliest.IsZero() || due.Before(earliest) {
			earliest = due
			index = i
		}
	}
	if index > 0 {
		entry := snapshot.Pending[index]
		pending := append([]frontier.Entry{entry}, snapshot.Pending[:index]...)
		snapshot.Pending = append(pending, snapshot.Pending[index+1:]...)
	}
	return snapshot
}
