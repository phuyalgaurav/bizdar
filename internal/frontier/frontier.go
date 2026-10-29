// Package frontier implements a bounded, deterministic metadata-only FIFO.
package frontier

import (
	"errors"
	"net/url"
	"sort"
	"strings"

	"github.com/phuyalgaurav/bizdar/internal/catalogs"
	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

type Entry struct {
	Root     catalogs.Root `json:"root"`
	URL      string        `json:"url"`
	Parent   string        `json:"parent"`
	Relation string        `json:"relation"`
	Depth    int           `json:"depth"`
}

type Queue struct {
	limit   int
	seen    map[string]bool
	entries []Entry
}

type Snapshot struct {
	Version string   `json:"version"`
	Limit   int      `json:"limit"`
	Seen    []string `json:"seen"`
	Pending []Entry  `json:"pending"`
}

func (q *Queue) Snapshot() Snapshot {
	seen := make([]string, 0, len(q.seen))
	for key := range q.seen {
		seen = append(seen, key)
	}
	sort.Strings(seen)
	return Snapshot{Version: "catalog-frontier-v1", Limit: q.limit, Seen: seen, Pending: append([]Entry{}, q.entries...)}
}

func Restore(s Snapshot) (*Queue, error) {
	if s.Version != "catalog-frontier-v1" || s.Limit < 1 || s.Limit > 1000 || len(s.Seen) > s.Limit || len(s.Pending) > len(s.Seen) {
		return nil, errors.New("invalid catalog frontier snapshot")
	}
	q := New(s.Limit)
	for _, key := range s.Seen {
		family, raw, ok := strings.Cut(key, " ")
		if !ok || (family != "ckan" && family != "stac" && family != "dcat-us" && family != "dcat-rdf" && family != catalogs.YorkFamily) || q.seen[key] {
			return nil, errors.New("invalid frontier seen key")
		}
		u, err := fetch.ParseURL(raw)
		if err != nil {
			return nil, err
		}
		u.RawQuery = u.Query().Encode()
		if u.String() != raw {
			return nil, errors.New("noncanonical frontier seen key")
		}
		q.seen[key] = true
	}
	pending := map[string]bool{}
	for _, entry := range s.Pending {
		if err := catalogs.ValidateRoot(entry.Root); err != nil {
			return nil, err
		}
		if entry.Depth < 0 || entry.Depth > 4 {
			return nil, errors.New("invalid frontier depth")
		}
		u, err := fetch.ParseURL(entry.URL)
		if err != nil {
			return nil, err
		}
		u.RawQuery = u.Query().Encode()
		key := entry.Root.Family + " " + u.String()
		if entry.URL != u.String() || !q.seen[key] || pending[key] {
			return nil, errors.New("inconsistent frontier pending key")
		}
		pending[key] = true
		q.entries = append(q.entries, entry)
	}
	return q, nil
}

func New(limit int) *Queue { return &Queue{limit: limit, seen: map[string]bool{}} }

func (q *Queue) Add(e Entry) (bool, error) {
	u, err := fetch.ParseURL(e.URL)
	if err != nil {
		return false, err
	}
	// Canonicalize query ordering, preserving repeated parameter value order.
	u.RawQuery = u.Query().Encode()
	e.URL = u.String()
	key := e.Root.Family + " " + e.URL
	if q.seen[key] {
		return false, nil
	}
	// Bound visited plus pending entries so loops cannot grow the dedup map.
	if q.limit < 1 || len(q.seen) >= q.limit {
		return false, errors.New("frontier capacity reached")
	}
	q.seen[key] = true
	q.entries = append(q.entries, e)
	return true, nil
}

func (q *Queue) Pop() (Entry, bool) {
	if len(q.entries) == 0 {
		return Entry{}, false
	}
	e := q.entries[0]
	q.entries[0] = Entry{}
	q.entries = q.entries[1:]
	return e, true
}

func (q *Queue) Len() int { return len(q.entries) }

func Origin(raw string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return ""
	}
	return u.Scheme + "://" + u.Host
}
