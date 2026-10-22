package frontier

import (
	"errors"
	"regexp"
	"slices"
	"sort"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

type WebSnapshot struct {
	Version       string     `json:"version"`
	ParserVersion string     `json:"parser_version"`
	Seed          string     `json:"seed"`
	Seen          []string   `json:"seen"`
	Pending       []WebEntry `json:"pending"`
}

func (q *WebQueue) Snapshot() WebSnapshot {
	seen := make([]string, 0, len(q.seen))
	for raw := range q.seen {
		seen = append(seen, raw)
	}
	sort.Strings(seen)
	return WebSnapshot{Version: "static-web-frontier-v1", ParserVersion: WebParserVersion, Seed: q.seed, Seen: seen, Pending: q.Pending()}
}

var webArtifactRef = regexp.MustCompile(`^urn:sha256:[a-f0-9]{64}$`)

// RestoreWeb derives scope and trap counters from retained canonical URLs.
// Approval comes from the immutable trusted input, never from this snapshot.
// A checkpoint handler additionally verifies the snapshot against its event log.
func RestoreWeb(s WebSnapshot, approval fetch.WebApproval) (*WebQueue, error) {
	if s.Version != "static-web-frontier-v1" || s.ParserVersion != WebParserVersion || len(s.Seen) == 0 || len(s.Seen) > webCapacity || len(s.Pending) > len(s.Seen) {
		return nil, errors.New("invalid web frontier snapshot bounds/version")
	}
	q, err := NewWeb(s.Seed, approval)
	if err != nil {
		return nil, err
	}
	if q.seed != s.Seed || !sort.StringsAreSorted(s.Seen) {
		return nil, errors.New("noncanonical web snapshot")
	}
	q.seen = map[string]bool{}
	q.shapes = map[string]int{}
	for _, raw := range s.Seen {
		u, reason := q.normalize(raw)
		if reason != "" || u.String() != raw || q.seen[raw] {
			return nil, errors.New("invalid or duplicate web seen URL")
		}
		q.seen[raw] = true
		q.shapes[webShape(u)]++
	}
	if !q.seen[q.seed] {
		return nil, errors.New("web frontier omitted seed history")
	}
	pending := map[string]bool{}
	for _, e := range s.Pending {
		if !q.seen[e.URL] || pending[e.URL] || e.Depth < 0 || e.Depth > 3 {
			return nil, errors.New("invalid web pending entry")
		}
		pending[e.URL] = true
		if e.Depth == 0 {
			if e.URL != q.seed || e.Parent != "" || e.Artifact != "" || e.Priority != -1 || len(s.Seen) != 1 {
				return nil, errors.New("web seed cannot rewind completed history")
			}
		} else {
			u, reason := q.normalize(e.URL)
			parent, parentReason := q.normalize(e.Parent)
			if reason != "" || parentReason != "" || !q.seen[parent.String()] || !webArtifactRef.MatchString(e.Artifact) || e.Priority != webPriority(u) {
				return nil, errors.New("invalid web link provenance/priority")
			}
		}
	}
	q.pending = append([]WebEntry{}, s.Pending...)
	ordered := append([]WebEntry{}, q.pending...)
	sortWebEntries(ordered)
	if !slices.Equal(ordered, q.pending) {
		return nil, errors.New("noncanonical web pending order")
	}
	return q, nil
}

func sortWebEntries(entries []WebEntry) {
	sort.SliceStable(entries, func(i, j int) bool {
		a, b := entries[i], entries[j]
		if a.Priority != b.Priority {
			return a.Priority < b.Priority
		}
		if a.Depth != b.Depth {
			return a.Depth < b.Depth
		}
		return a.URL < b.URL
	})
}
