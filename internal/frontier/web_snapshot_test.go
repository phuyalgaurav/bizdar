package frontier

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func TestWebSnapshotRestoresOrderingDedupAndTrapHistory(t *testing.T) {
	q, seed := navigationQueue(t)
	ref := "urn:sha256:" + strings.Repeat("a", 64)
	_, err := q.Expand(seed, seed.URL, ref, []byte(`<a href="/contact">C</a><a href="/about">A</a><a href="/list?page=1">1</a><a href="/list?page=2">2</a>`))
	if err != nil {
		t.Fatal(err)
	}
	contact, _ := q.Pop()
	q.Observe("https://www.example.com/contact")
	_, err = q.Expand(contact, "https://www.example.com/contact", ref, []byte(`<a href="https://example.com/list?page=3">3</a>`))
	if err != nil {
		t.Fatal(err)
	}
	wire, _ := json.Marshal(q.Snapshot())
	var snapshot WebSnapshot
	if err := json.Unmarshal(wire, &snapshot); err != nil {
		t.Fatal(err)
	}
	restored, err := RestoreWeb(snapshot, navigationApproval())
	if err != nil || !reflect.DeepEqual(restored.Snapshot(), q.Snapshot()) {
		t.Fatal("frontier changed across serialization", err)
	}
	for _, queue := range []*WebQueue{q, restored} {
		d, err := queue.Expand(contact, contact.URL, ref, []byte(`<a href="/contact">Again</a><a href="/list?page=4">4</a>`))
		if err != nil || d[0].Reason != "duplicate_url" || d[1].Reason != "repeated_path_query_shape" {
			t.Fatal("restart reset dedup/shape counters", d, err)
		}
	}
	if !reflect.DeepEqual(restored.Snapshot(), q.Snapshot()) {
		t.Fatal("restored traversal diverged")
	}
}

func TestWebSnapshotRejectsForgedOrMissingHistory(t *testing.T) {
	q, seed := navigationQueue(t)
	q.Expand(seed, seed.URL, "urn:sha256:"+strings.Repeat("a", 64), []byte(`<a href="/contact">C</a><a href="/about">A</a>`))
	for _, kind := range []string{"version", "parser", "seed", "missing_seed", "duplicate", "unsorted", "origin", "pending_unseen", "pending_duplicate", "depth", "priority", "parent", "artifact", "order", "rewind", "capacity"} {
		t.Run(kind, func(t *testing.T) {
			wire, _ := json.Marshal(q.Snapshot())
			var s WebSnapshot
			json.Unmarshal(wire, &s)
			switch kind {
			case "version":
				s.Version = "changed"
			case "parser":
				s.ParserVersion = "changed"
			case "seed":
				s.Seed += "?utm_source=x"
			case "missing_seed":
				s.Seen = s.Seen[1:]
			case "duplicate":
				s.Seen = append(s.Seen[:1], s.Seen...)
			case "unsorted":
				s.Seen[0], s.Seen[1] = s.Seen[1], s.Seen[0]
			case "origin":
				s.Seen = append(s.Seen, "https://zzz.example.com/private")
			case "pending_unseen":
				s.Pending[0].URL += "/unknown"
			case "pending_duplicate":
				s.Pending = append(s.Pending[:1], s.Pending...)
			case "depth":
				s.Pending[0].Depth = 4
			case "priority":
				s.Pending[0].Priority = -1
			case "parent":
				s.Pending[0].Parent = "https://example.com/unknown"
			case "artifact":
				s.Pending[0].Artifact = "unretained"
			case "order":
				s.Pending[0], s.Pending[1] = s.Pending[1], s.Pending[0]
			case "rewind":
				s.Pending = append([]WebEntry{seed}, s.Pending...)
			case "capacity":
				s.Seen = make([]string, 257)
			}
			if _, err := RestoreWeb(s, navigationApproval()); err == nil {
				t.Fatal("invalid snapshot accepted")
			}
		})
	}
}
