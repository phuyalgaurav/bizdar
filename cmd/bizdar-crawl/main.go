// bizdar-crawl is the first metadata-acquisition slice, not the full lead pipeline.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/phuyalgaurav/bizdar/internal/catalogs"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/frontier"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type bootstrap struct {
	Version  string          `json:"version"`
	Profiles []fetch.Profile `json:"profiles"`
	Roots    []catalogs.Root `json:"roots"`
	snapshot []byte
}

type event struct {
	Entry        frontier.Entry `json:"entry"`
	Capture      fetch.Capture  `json:"capture"`
	Page         catalogs.Page  `json:"page"`
	Error        string         `json:"error,omitempty"`
	Deferred     []string       `json:"deferred"`
	failure      error
	localFailure error
}

type report struct {
	Version       string    `json:"version"`
	ParserVersion string    `json:"parser_version"`
	Mission       string    `json:"mission_id"`
	BootstrapHash string    `json:"bootstrap_sha256"`
	StartedAt     time.Time `json:"started_at"`
	CompletedAt   time.Time `json:"completed_at"`
	Events        []event   `json:"events"`
	Pending       int       `json:"pending"`
	StopReason    string    `json:"stop_reason"`
}

func readJSON(path string, value any, max int64) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, max+1))
	if err != nil || int64(len(data)) > max {
		return nil, errors.New("input exceeds file limit or cannot be read")
	}
	if err = exactJSON(data, value); err != nil {
		return nil, err
	}
	return data, nil
}

func config(path string) (bootstrap, string, error) {
	var cfg bootstrap
	data, err := readJSON(path, &cfg, 1<<20)
	if err != nil {
		return cfg, "", err
	}
	if cfg.Version != "catalog-bootstrap-v1" || len(cfg.Roots) == 0 || len(cfg.Roots) > 20 || len(cfg.Profiles) > 40 {
		return cfg, "", errors.New("invalid bootstrap configuration")
	}
	for _, r := range cfg.Roots {
		if err := catalogs.ValidateRoot(r); err != nil {
			return cfg, "", err
		}
	}
	h := sha256.Sum256(data)
	cfg.snapshot = data
	return cfg, hex.EncodeToString(h[:]), nil
}

// Stable metadata parse replay. Network events are never reissued, and supplied
// candidate bodies are not trusted: parse the checksum-verified original bytes.
func replay(cfg bootstrap, hash, path string, store *platform.ArtifactStore) (report, error) {
	var saved report
	if _, err := readJSON(path, &saved, 32<<20); err != nil {
		return saved, err
	}
	return verifyReplay(saved, hash, store)
}

func verifyReplay(saved report, hash string, store *platform.ArtifactStore) (report, error) {
	if saved.Version != "catalog-run-v1" || !catalogs.SupportedParser(saved.ParserVersion) || saved.BootstrapHash != hash || len(saved.Events) > 100 {
		return report{}, errors.New("incompatible replay manifest")
	}
	for i := range saved.Events {
		e := &saved.Events[i]
		if e.Error != "" {
			continue
		}
		data, err := store.Read(e.Capture.Artifact.SHA256, 8<<20)
		if err != nil {
			return report{}, fmt.Errorf("replay event %d: %w", i, err)
		}
		if int64(len(data)) != e.Capture.Artifact.ByteCount {
			return report{}, errors.New("replay byte count mismatch")
		}
		parsed, err := catalogs.ParseVersion(saved.ParserVersion, e.Entry.Root, e.Capture, data, saved.Mission)
		if err != nil {
			return report{}, err
		}
		before, _ := json.Marshal(e.Page)
		after, _ := json.Marshal(parsed)
		if !bytes.Equal(before, after) {
			return report{}, fmt.Errorf("replay output differs at event %d", i)
		}
		e.Page = parsed
	}
	return saved, nil
}

type capturer interface {
	Get(context.Context, string) (fetch.Capture, error)
}

func crawl(ctx context.Context, cfg bootstrap, hash, mission string, pages int, client capturer, store *platform.ArtifactStore) report {
	r := report{Version: "catalog-run-v1", ParserVersion: catalogs.ParserVersion, Mission: mission, BootstrapHash: hash, StartedAt: time.Now().UTC(), Events: []event{}}
	q := frontier.New(1000)
	for _, root := range cfg.Roots {
		for _, start := range root.StartURLs() {
			_, _ = q.Add(frontier.Entry{Root: root, URL: start, Relation: "bootstrap"})
		}
	}
	allowed := map[string]fetch.Profile{}
	for _, p := range cfg.Profiles {
		u, _ := fetch.ParseURL(p.Origin)
		allowed[frontier.Origin(u.String())] = p
	}
	for len(r.Events) < pages && ctx.Err() == nil {
		entry, ok := q.Pop()
		if !ok {
			break
		}
		e := probeCatalog(ctx, entry, allowed, client, store, q, catalogs.ParserVersion, mission)
		r.Events = append(r.Events, e)
	}
	r.Pending = q.Len()
	r.StopReason = "reachable_frontier_exhausted"
	if q.Len() > 0 {
		r.StopReason = "metadata_probe_limit"
	}
	if ctx.Err() != nil {
		r.StopReason = "cancelled"
	}
	r.CompletedAt = time.Now().UTC()
	return r
}

func probeCatalog(ctx context.Context, entry frontier.Entry, allowed map[string]fetch.Profile, client capturer, store *platform.ArtifactStore, q *frontier.Queue, parserVersion string, mission string) event {
	e := event{Entry: entry, Deferred: []string{}, Page: catalogs.Page{Candidates: []catalogs.Candidate{}, Links: []catalogs.Link{}}}
	var capture fetch.Capture
	var err error
	if entry.Root.Family == "dcat-rdf" {
		if rdfClient, ok := client.(interface {
			GetRDF(context.Context, string) (fetch.Capture, error)
		}); ok {
			capture, err = rdfClient.GetRDF(ctx, entry.URL)
		} else {
			err = errors.New("RDF metadata transport unavailable")
		}
	} else {
		capture, err = client.Get(ctx, entry.URL)
	}
	e.failure = err
	e.Capture = capture
	if err == nil {
		var data []byte
		data, err = store.Read(capture.Artifact.SHA256, 8<<20)
		if err != nil {
			e.localFailure = err
		}
		if err == nil {
			e.Page, err = catalogs.ParseVersion(parserVersion, entry.Root, capture, data, mission)
		}
	}
	if err != nil {
		e.Error = err.Error()
	} else {
		for _, link := range e.Page.Links {
			if entry.Depth >= 4 {
				e.Deferred = append(e.Deferred, "depth_limit: "+link.URL)
				continue
			}
			profile, approved := allowed[frontier.Origin(link.URL)]
			if !approved {
				e.Deferred = append(e.Deferred, "unapproved_metadata_origin: "+link.URL)
				continue
			}
			if link.Family == "publisher" {
				if profile.DiscoveryFamily != "ckan" {
					e.Deferred = append(e.Deferred, "unrecognized_publisher_catalog_protocol: "+link.URL)
					continue
				}
				apiOrigin := link.URL
				if profile.DiscoveryOrigin != "" {
					apiOrigin = profile.DiscoveryOrigin
				}
				child := catalogs.Root{URL: strings.TrimSuffix(apiOrigin, "/") + "/api/3/action/package_search?rows=5&start=0", Family: "ckan", Publisher: link.Publisher, Countries: append([]string{}, profile.DiscoveryCountries...), QueryTerms: append([]string{}, entry.Root.QueryTerms...)}
				if child.Publisher == "" || len([]rune(child.Publisher)) > 300 {
					child.Publisher = "Discovered public CKAN catalog"
				}
				if len(child.QueryTerms) == 0 {
					child.QueryTerms = []string{"business"}
				}
				for _, start := range child.StartURLs() {
					if _, err := q.Add(frontier.Entry{Root: child, URL: start, Parent: capture.SourceURL, Relation: "publisher_catalog", Depth: entry.Depth + 1}); err != nil {
						e.Deferred = append(e.Deferred, err.Error()+": "+start)
					}
				}
				continue
			}
			child := entry.Root
			child.Family = link.Family
			_, err := q.Add(frontier.Entry{Root: child, URL: link.URL, Parent: capture.SourceURL, Relation: link.Relation, Depth: entry.Depth + 1})
			if err != nil {
				e.Deferred = append(e.Deferred, err.Error()+": "+link.URL)
			}
		}
	}
	return e
}

func run(ctx context.Context, args []string, out io.Writer) error {
	flags := flag.NewFlagSet("bizdar-crawl", flag.ContinueOnError)
	bootstrapPath := flags.String("bootstrap", "config/catalog-bootstrap/roots.v1.json", "shipped catalog entrypoints and metadata access profiles")
	artifactPath := flags.String("artifacts", "data/acquisition/artifacts", "private artifact directory")
	budget := flags.String("budget-id", "", "existing active shared PostgreSQL budget UUID")
	mission := flags.String("mission-id", "", "mission UUID (required for new runs)")
	pages := flags.Int("pages", 10, "maximum frontier probes (1–100); each permits at most four HTTP hops")
	replayPath := flags.String("replay", "", "replay a saved manifest from captured bytes without network/database access")
	searchInput := flags.String("search", "", "metered fixed-loopback search from an immutable input JSON")
	replaySearch := flags.String("replay-search", "", "replay a complete retained search report without network/database access")
	searchInputRef := flags.String("search-input-ref", "", "expected immutable input reference for search replay")
	webInput := flags.String("web-capture", "", "capture one policy-approved public page from an immutable input JSON; robots directives are not enforced")
	webCrawl := flags.String("web-crawl", "", "follow bounded static navigation within one approved domain using an eight-attempt baseline")
	enqueueWeb := flags.String("enqueue-web-cycle", "", "enqueue durable static navigation from an immutable web-crawl input JSON")
	workWeb := flags.Int("work-web-jobs", 0, "process up to this many ready evidence-capture checkpoints (1–100)")
	previewSource := flags.String("preview-catalog-run", "", "evaluate verified catalog candidates and capture policy-permitted distributions")
	policyPath := flags.String("source-policy", "config/discovery/source-policy.v1.json", "trusted versioned research-preview rules")
	previewLimit := flags.Int("preview-limit", 4, "maximum distribution probes (1–20)")
	previewSkip := flags.String("preview-skip", "", "private JSON list of previously admitted candidate IDs to skip")
	enqueueCycle := flags.Bool("enqueue-catalog-cycle", false, "enqueue a durable catalog cycle from shipped entrypoints")
	workJobs := flags.Int("work-catalog-jobs", 0, "process up to this many ready durable catalog checkpoints (1–100)")
	cycleKey := flags.String("catalog-cycle", time.Now().UTC().Format("2006-01-02"), "stable refresh-cycle key, normally a UTC date")
	missionPath := flags.String("mission", "config/discovery/mission.v1.json", "frozen acquisition mission configuration")
	if err := flags.Parse(args); err != nil {
		return err
	}
	modes := 0
	for _, active := range []bool{*enqueueCycle, *workJobs != 0, *replayPath != "", *previewSource != "", *webInput != "", *webCrawl != "", *enqueueWeb != "", *workWeb != 0, *searchInput != "", *replaySearch != ""} {
		if active {
			modes++
		}
	}
	if flags.NArg() != 0 || *pages < 1 || *pages > 100 || *previewLimit < 1 || *previewLimit > 20 || modes > 1 || *workJobs < 0 || *workJobs > 100 || *workWeb < 0 || *workWeb > 100 {
		return errors.New("unexpected arguments or invalid page limit")
	}
	if (*replaySearch == "") != (*searchInputRef == "") {
		return errors.New("search replay requires its expected input reference")
	}
	var cfg bootstrap
	var hash string
	var err error
	if *enqueueWeb == "" && *workWeb == 0 && *replaySearch == "" {
		cfg, hash, err = config(*bootstrapPath)
		if err != nil {
			return err
		}
	}
	store, err := platform.NewArtifactStore(*artifactPath)
	if err != nil {
		return err
	}
	defer store.Close()
	if *replaySearch != "" {
		var saved fetch.SearchReport
		if _, err := readJSON(*replaySearch, &saved, 4<<20); err != nil {
			return err
		}
		replayed, err := fetch.ReplaySearchReport(*searchInputRef, saved, store)
		if err != nil {
			return err
		}
		return encodeCycleOutput(out, replayed)
	}
	if *searchInput != "" {
		return captureSearchInput(ctx, *searchInput, *budget, store, out)
	}
	// Retain exact bootstrap bytes, so future configuration edits cannot make
	// an old run irreproducible solely because only its hash was saved.
	if len(cfg.snapshot) > 0 {
		if _, err := store.Put(bytes.NewReader(cfg.snapshot), 1<<20); err != nil {
			return err
		}
	}
	if *webInput != "" {
		return captureWebInput(ctx, *webInput, *budget, cfg, store, out)
	}
	if *webCrawl != "" {
		return captureWebCrawl(ctx, *webCrawl, *budget, cfg, store, out)
	}
	if *enqueueWeb != "" || *workWeb > 0 {
		conn, err := catalogConnection(ctx)
		if err != nil {
			return err
		}
		defer conn.Close(context.Background())
		if *enqueueWeb != "" {
			id, err := seedWebCycle(ctx, *enqueueWeb, *mission, *budget, *missionPath, conn, store)
			if err != nil {
				return err
			}
			return encodeCycleOutput(out, map[string]any{"version": "web-cycle-enqueue-v1", "job_id": id})
		}
		queue, err := platform.NewQueue(conn)
		if err != nil {
			return err
		}
		reaped, err := queue.ReapExpired(ctx)
		if err != nil {
			return err
		}
		results := []webCheckpointResult{}
		for n := 0; n < *workWeb; n++ {
			result, err := workWebOnce(ctx, conn, store)
			if err != nil {
				return err
			}
			if result == nil {
				break
			}
			results = append(results, *result)
		}
		return encodeCycleOutput(out, map[string]any{"version": "web-checkpoint-worker-run-v1", "completed": len(results), "expired_jobs_reaped": reaped, "results": results})
	}
	if *enqueueCycle || *workJobs > 0 {
		conn, err := catalogConnection(ctx)
		if err != nil {
			return err
		}
		defer conn.Close(context.Background())
		if *enqueueCycle {
			id, err := seedCatalogCycle(ctx, cfg, hash, *mission, *budget, *cycleKey, *missionPath, *pages, conn, store)
			if err != nil {
				return err
			}
			return encodeCycleOutput(out, map[string]any{"version": "catalog-cycle-enqueue-v1", "job_id": id, "cycle": *cycleKey})
		}
		queue, err := platform.NewQueue(conn)
		if err != nil {
			return err
		}
		reaped, err := queue.ReapExpired(ctx)
		if err != nil {
			return err
		}
		results := []catalogCycleResult{}
		for i := 0; i < *workJobs; i++ {
			result, err := workCatalogOnce(ctx, conn, store, "acquisition-catalog")
			if err != nil {
				return err
			}
			if result == nil {
				break
			}
			results = append(results, *result)
		}
		return encodeCycleOutput(out, map[string]any{"version": "catalog-checkpoint-worker-run-v1", "completed": len(results), "expired_jobs_reaped": reaped, "results": results})
	}
	if *previewSource != "" {
		source, policy, sourceHash, policyHash, err := loadPreviewSource(cfg, hash, *previewSource, *policyPath, store)
		if err != nil {
			return err
		}
		planned, err := planPreviews(source, policy, sourceHash, policyHash, time.Now().UTC())
		if err != nil {
			return err
		}
		skipped := map[string]bool{}
		if *previewSkip != "" {
			var ids []string
			if _, err := readJSON(*previewSkip, &ids, 128<<10); err != nil {
				return err
			}
			skipped, err = previewSkips(planned, ids)
			if err != nil {
				return err
			}
		}
		allowed := false
		for _, r := range planned.Results {
			if r.Status == "preview_allowed" && !skipped[r.Admission.Candidate.CandidateID] {
				allowed = true
				break
			}
		}
		if allowed {
			client, conn, err := newClient(ctx, *budget, cfg, store)
			if err != nil {
				return err
			}
			defer conn.Close(context.Background())
			defer client.Close()
			planned = acquirePreviews(ctx, planned, *previewLimit, client, skipped)
		}
		encoder := json.NewEncoder(out)
		encoder.SetIndent("", "  ")
		if err := encoder.Encode(planned); err != nil {
			return err
		}
		for _, r := range planned.Results {
			if r.Status == "fetch_failed" {
				return errors.New("one or more preview downloads failed; inspect result dispositions")
			}
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return nil
	}
	var result report
	if *replayPath != "" {
		result, err = replay(cfg, hash, *replayPath, store)
	} else {
		// UUID validation uses the existing job fingerprint helper rather than
		// accepting IDs that would later fail the shared wire contract.
		zero := strings.Repeat("0", 64)
		if *mission == "" {
			return errors.New("mission-id is required")
		}
		if _, err := platform.JobFingerprint("catalog_search", "urn:sha256:"+zero, zero, zero, "", *mission); err != nil {
			return err
		}
		*mission = strings.ToLower(*mission)
		client, conn, err := newClient(ctx, *budget, cfg, store)
		if err != nil {
			return err
		}
		defer conn.Close(context.Background())
		defer client.Close()
		result = crawl(ctx, cfg, hash, *mission, *pages, client, store)
	}
	if err != nil {
		return err
	}
	encoder := json.NewEncoder(out)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(result); err != nil {
		return err
	}
	// Emit the report on partial/complete failure, but make failure observable to
	// supervisors instead of treating an empty set of successful probes as health.
	successful := 0
	for _, e := range result.Events {
		if e.Error == "" {
			successful++
		}
	}
	if successful == 0 {
		return errors.New("no catalog metadata probe succeeded; inspect run events")
	}
	return nil
}

func egressStateDir() string {
	if path := os.Getenv("BIZDAR_EGRESS_STATE_DIR"); path != "" {
		return path
	}
	return "data/acquisition/egress"
}

func newClient(ctx context.Context, budget string, cfg bootstrap, store *platform.ArtifactStore) (*fetch.Client, *pgx.Conn, error) {
	return newClientWithWebLimit(ctx, budget, cfg, store, 8, "")
}

func newClientWithWebLimit(ctx context.Context, budget string, cfg bootstrap, store *platform.ArtifactStore, maxPages int, refreshUTC string) (*fetch.Client, *pgx.Conn, error) {
	if os.Getenv("BIZDAR_DATABASE_URL") == "" {
		return nil, nil, errors.New("BIZDAR_DATABASE_URL is required for shared budget accounting")
	}
	conn, err := pgx.Connect(ctx, os.Getenv("BIZDAR_DATABASE_URL"))
	if err != nil {
		return nil, nil, errors.New("acquisition database connection failed")
	}
	ledger, err := platform.NewBudgetLedger(conn)
	if err == nil {
		var client *fetch.Client
		client, err = fetch.New(fetch.Config{BudgetID: budget, MaxBodyBytes: 8 << 20, Timeout: 30 * time.Second, MinHostInterval: 2 * time.Second, Concurrency: 8, Profiles: cfg.Profiles, Observe: observeTransfer, SharedStateDir: egressStateDir(), WebPageLimit: maxPages, WebRefreshUTC: refreshUTC}, ledger, store)
		if err == nil {
			return client, conn, nil
		}
	}
	conn.Close(context.Background())
	return nil, nil, err
}

// Structured progress goes to stderr so supervisors can distinguish a live
// body transfer from a queued/reserved request. Publication remains stdout.
func observeTransfer(event fetch.TransferEvent) {
	_ = json.NewEncoder(os.Stderr).Encode(event)
}

func main() {
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt)
	defer cancel()
	if err := run(ctx, os.Args[1:], os.Stdout); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
