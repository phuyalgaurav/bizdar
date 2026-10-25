package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/catalogs"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"github.com/phuyalgaurav/bizdar/internal/platform"
)

type previewResult struct {
	Admission catalogs.Admission `json:"admission"`
	Capture   *fetch.Capture     `json:"capture,omitempty"`
	Status    string             `json:"status"`
	Error     string             `json:"error,omitempty"`
}

type previewReport struct {
	Version              string          `json:"version"`
	CatalogRunSHA256     string          `json:"catalog_run_sha256"`
	PolicySHA256         string          `json:"policy_sha256"`
	CatalogParserVersion string          `json:"catalog_parser_version"`
	MissionID            string          `json:"mission_id"`
	EvaluatedAt          time.Time       `json:"evaluated_at"`
	Results              []previewResult `json:"results"`
	StopReason           string          `json:"stop_reason"`
}

type previewFetcher interface {
	GetPreview(context.Context, string, fetch.PreviewApproval) (fetch.Capture, error)
}

func loadPreviewSource(cfg bootstrap, bootstrapHash, path, policyPath string, store *platform.ArtifactStore) (report, catalogs.SourcePolicy, string, string, error) {
	var source report
	var policy catalogs.SourcePolicy
	data, err := readJSON(path, &source, 32<<20)
	if err != nil {
		return source, policy, "", "", err
	}
	// Reparse original bytes and require candidate/link equality before applying
	// any rights rule; a patched manifest policy_status cannot authorize I/O.
	verified, err := verifyReplay(source, bootstrapHash, store)
	if err != nil {
		return source, policy, "", "", err
	}
	policyData, err := readJSON(policyPath, &policy, 1<<20)
	if err != nil {
		return source, policy, "", "", err
	}
	if err := policy.Validate(); err != nil {
		return source, policy, "", "", err
	}
	if _, err := store.Put(bytes.NewReader(policyData), 1<<20); err != nil {
		return source, policy, "", "", err
	}
	if _, err := store.Put(bytes.NewReader(data), 32<<20); err != nil {
		return source, policy, "", "", err
	}
	dataHash, policyHash := sha256.Sum256(data), sha256.Sum256(policyData)
	return verified, policy, hex.EncodeToString(dataHash[:]), hex.EncodeToString(policyHash[:]), nil
}

func planPreviews(source report, policy catalogs.SourcePolicy, sourceHash, policyHash string, now time.Time) (previewReport, error) {
	r := previewReport{Version: "distribution-preview-run-v1", CatalogRunSHA256: sourceHash, PolicySHA256: policyHash,
		CatalogParserVersion: source.ParserVersion, MissionID: source.Mission, EvaluatedAt: now, Results: []previewResult{}, StopReason: "all_candidates_disposed"}
	seen := map[string]bool{}
	for _, event := range source.Events {
		if event.Error != "" {
			continue
		}
		for _, candidate := range event.Page.Candidates {
			if seen[candidate.CandidateID] {
				continue
			}
			if len(seen) >= 1000 {
				return r, errors.New("preview candidate capacity reached")
			}
			seen[candidate.CandidateID] = true
			admission := policy.PermitPreview(candidate, now)
			r.Results = append(r.Results, previewResult{Admission: admission, Status: admission.Status})
		}
	}
	return r, nil
}

func previewSkips(r previewReport, ids []string) (map[string]bool, error) {
	if len(ids) > 1000 {
		return nil, errors.New("preview skip capacity reached")
	}
	known, skipped := map[string]bool{}, map[string]bool{}
	for _, entry := range r.Results {
		known[entry.Admission.Candidate.CandidateID] = true
	}
	for _, id := range ids {
		if !known[id] || skipped[id] {
			return nil, errors.New("preview skip is unknown or duplicated")
		}
		skipped[id] = true
	}
	return skipped, nil
}

func acquirePreviews(ctx context.Context, r previewReport, limit int, client previewFetcher, skip ...map[string]bool) previewReport {
	attempted := 0
	for i := range r.Results {
		entry := &r.Results[i]
		if entry.Admission.Status != "preview_allowed" {
			continue
		}
		if len(skip) > 0 && skip[0][entry.Admission.Candidate.CandidateID] {
			entry.Status = "pending"
			continue
		}
		if ctx.Err() != nil {
			entry.Status = "pending"
			r.StopReason = "cancelled"
			continue
		}
		if attempted >= limit {
			entry.Status = "pending"
			r.StopReason = "preview_probe_limit"
			continue
		}
		attempted++
		capture, err := client.GetPreview(ctx, *entry.Admission.Candidate.DistributionURL, *entry.Admission.Approval)
		entry.Capture = &capture
		entry.Status = "captured"
		if err != nil {
			entry.Status = "fetch_failed"
			entry.Error = err.Error()
		}
	}
	return r
}
