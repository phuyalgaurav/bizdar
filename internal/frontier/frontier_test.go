package frontier

import (
	"encoding/json"
	"testing"

	"github.com/phuyalgaurav/bizdar/internal/catalogs"
)

func TestDedupBoundsAndOrder(t *testing.T) {
	q := New(2)
	root := catalogs.Root{Family: "stac"}
	for i, raw := range []string{"https://EXAMPLE.com:443/a?b=2&a=1", "https://example.com/a?a=1&b=2", "https://example.com/b"} {
		added, err := q.Add(Entry{Root: root, URL: raw})
		if err != nil || added != (i != 1) {
			t.Fatalf("dedup: %d %v %v", i, added, err)
		}
	}
	e, ok := q.Pop()
	if !ok || e.URL != "https://example.com/a?a=1&b=2" {
		t.Fatal("FIFO changed")
	}
	if _, err := q.Add(Entry{Root: root, URL: "https://example.com/c"}); err == nil {
		t.Fatal("visited-state cap bypassed")
	}
	if q.Len() != 1 {
		t.Fatal("frontier grew beyond cap")
	}
}

func TestSnapshotRestoresFIFOAndAllVisitedDeduplication(t *testing.T) {
	q := New(4)
	root := catalogs.Root{URL: "https://example.com/catalog.json", Family: "stac", Publisher: "Synthetic", Countries: []string{}}
	for _, path := range []string{"a", "b", "c"} {
		if _, err := q.Add(Entry{Root: root, URL: "https://example.com/" + path}); err != nil {
			t.Fatal(err)
		}
	}
	q.Pop()
	before, _ := json.Marshal(q.Snapshot())
	var snapshot Snapshot
	if err := json.Unmarshal(before, &snapshot); err != nil {
		t.Fatal(err)
	}
	restored, err := Restore(snapshot)
	if err != nil {
		t.Fatal(err)
	}
	after, _ := json.Marshal(restored.Snapshot())
	if string(before) != string(after) {
		t.Fatal("frontier snapshot replay changed")
	}
	if added, _ := restored.Add(Entry{Root: root, URL: "https://example.com/a"}); added {
		t.Fatal("visited entry was forgotten")
	}
	first, _ := restored.Pop()
	if first.URL != "https://example.com/b" {
		t.Fatal("pending order changed")
	}
	for _, kind := range []string{"missing_seen", "duplicate_pending", "excessive_depth", "unknown_version"} {
		copy := q.Snapshot()
		switch kind {
		case "missing_seen":
			copy.Seen = nil
		case "duplicate_pending":
			copy.Pending = append(copy.Pending, copy.Pending[0])
		case "excessive_depth":
			copy.Pending[0].Depth = 5
		case "unknown_version":
			copy.Version = "invented"
		}
		if _, err := Restore(copy); err == nil {
			t.Errorf("accepted invalid snapshot: %s", kind)
		}
	}
}
