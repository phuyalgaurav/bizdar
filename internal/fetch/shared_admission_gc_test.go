package fetch

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func deadlineKey(host string) string {
	h := sha256.Sum256([]byte(host))
	return "host-" + hex.EncodeToString(h[:])
}
func smallHostIndex(t *testing.T, concurrency, limit int) (*SharedAdmission, string) {
	t.Helper()
	a, path := sharedFixture(t, concurrency)
	a.config.HostLimit = limit
	if err := a.write("configuration.json", a.config); err != nil {
		t.Fatal(err)
	}
	return a, path
}
func differentHost(host string) string { return "another-" + host }

func TestExpiredHostRecordsRecycleAndFenceOldMutexReferences(t *testing.T) {
	a, path := smallHostIndex(t, 1, 1)
	old := acquireTest(t, a, "expired.example.com")
	old.Release()

	key := deadlineKey("expired.example.com")
	stale, err := a.openRegular(key + ".lock")
	if err != nil {
		t.Fatal(err)
	}
	defer stale.Close()
	fresh := acquireTest(t, a, differentHost("expired.example.com"))
	defer fresh.Release()
	if _, err := os.Stat(filepath.Join(path, key+".json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expired record retained at capacity: %v", err)
	}
	// A waiter may retain an open descriptor to the unlinked mutex. Acquiring
	// that inode is not permission to dispatch against the current host.
	locked, err := tryLock(stale)
	if err != nil || !locked {
		t.Fatal(err)
	}
	current, err := a.currentHostLock(admissionContext(t, time.Second), key, stale)
	if err != nil || current {
		t.Fatalf("unlinked inode could admit a request: %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, key+".lock")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expired mutex not reclaimed: %v", err)
	}
	records, _ := filepath.Glob(filepath.Join(path, "host-*.json"))
	if len(records) != 1 {
		t.Fatalf("host bound lost: %d", len(records))
	}
}

func TestReclamationPreservesFutureAndActiveHostState(t *testing.T) {
	a, path := smallHostIndex(t, 2, 3)
	expired := acquireTest(t, a, "expired.example.com")
	expired.Release()
	held := acquireTest(t, a, "held.example.com")
	if err := held.Backoff(time.Now().Add(2 * time.Hour)); err != nil {
		t.Fatal(err)
	}
	held.Release()
	active := acquireTest(t, a, "active.example.com")
	defer active.Release()
	// A claimant can hold a host mutex while an older expired record is still on
	// disk, before global-slot admission writes its new uncertainty deadline.
	if err := a.write(deadlineKey("active.example.com")+".json", hostDeadline{Version: "host-egress-deadline-v1", Host: "active.example.com", NotBefore: time.Now().Add(-time.Hour)}); err != nil {
		t.Fatal(err)
	}
	protected := map[string][]byte{}
	for _, host := range []string{"held.example.com", "active.example.com"} {
		protected[host], _ = os.ReadFile(filepath.Join(path, deadlineKey(host)+".json"))
	}
	host := differentHost("expired.example.com")
	fresh := acquireTest(t, a, host)
	fresh.Release()
	for host, before := range protected {
		after, err := os.ReadFile(filepath.Join(path, deadlineKey(host)+".json"))
		if err != nil || string(after) != string(before) {
			t.Fatalf("protected deadline changed: %s", host)
		}
	}
}

func TestConcurrentNewHostsReserveIndexSlotsBeforeDispatch(t *testing.T) {
	a, path := smallHostIndex(t, 2, 1)
	var accepted atomic.Int32
	var wg sync.WaitGroup
	for i := 0; i < 20; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			ctx, cancel := context.WithTimeout(context.Background(), time.Second)
			defer cancel()
			l, err := a.Acquire(ctx, fmt.Sprintf("concurrent-%d.example.com", i))
			if err != nil {
				if !errors.Is(err, ErrAdmissionStore) && !errors.Is(err, context.DeadlineExceeded) {
					t.Errorf("unexpected admission: %v", err)
				}
				return
			}
			accepted.Add(1)
			if err := l.Backoff(time.Now().Add(time.Hour)); err != nil {
				t.Error(err)
			}
			if err := l.Release(); err != nil {
				t.Error(err)
			}
		}(i)
	}
	wg.Wait()
	records, _ := filepath.Glob(filepath.Join(path, "host-*.json"))
	if accepted.Load() != 1 || len(records) != 1 {
		t.Fatalf("concurrent capacity bypass: accepted=%d records=%d", accepted.Load(), len(records))
	}
}

func TestMalformedExpiredRecordCannotBeReclaimedAsFreeCapacity(t *testing.T) {
	a, path := smallHostIndex(t, 1, 1)
	key := deadlineKey("original.example.com")
	if err := a.write(key+".json", hostDeadline{Version: "host-egress-deadline-v1", Host: "different.example.com", NotBefore: time.Now().Add(-time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(path, key+".lock"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	before, _ := os.ReadFile(filepath.Join(path, key+".json"))
	_, err := a.Acquire(admissionContext(t, time.Second), differentHost("original.example.com"))
	if !errors.Is(err, ErrAdmissionStore) {
		t.Fatalf("malformed provenance bypass: %v", err)
	}
	after, _ := os.ReadFile(filepath.Join(path, key+".json"))
	if string(before) != string(after) {
		t.Fatal("malformed state silently repaired")
	}
}

func legacyAdmissionRoot(t *testing.T) (string, []byte, string, []byte) {
	t.Helper()
	root := filepath.Join(t.TempDir(), "egress")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	cfg := admissionConfig{Version: "shared-egress-admission-v1", Concurrency: 1, Interval: 2 * time.Second, HostLimit: 10000}
	body, _ := json.Marshal(cfg)
	if err := os.WriteFile(filepath.Join(root, "configuration.json"), body, 0600); err != nil {
		t.Fatal(err)
	}
	key := deadlineKey("held.example.com")
	deadline, _ := json.Marshal(hostDeadline{Version: "host-egress-deadline-v1", Host: "held.example.com", NotBefore: time.Now().Add(time.Hour)})
	if err := os.WriteFile(filepath.Join(root, key+".json"), deadline, 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, key+".lock"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	return root, body, key, deadline
}

func TestLegacyProtocolUpgradeRequiresIdleSlotsAndPreservesDeadlines(t *testing.T) {
	path, before, key, deadline := legacyAdmissionRoot(t)
	slot, err := os.OpenFile(filepath.Join(path, "slot-00.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		t.Fatal(err)
	}
	locked, err := tryLock(slot)
	if err != nil || !locked {
		t.Fatal(err)
	}
	if a, err := NewSharedAdmission(path, 1, 2*time.Second); !errors.Is(err, ErrAdmissionStore) {
		if a != nil {
			a.Close()
		}
		t.Fatalf("upgraded while an old outbound lease was active: %v", err)
	}
	unchanged, _ := os.ReadFile(filepath.Join(path, "configuration.json"))
	if string(unchanged) != string(before) {
		t.Fatal("busy upgrade changed configuration")
	}
	unlockFile(slot)
	a, err := NewSharedAdmission(path, 1, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer a.Close()
	after, err := os.ReadFile(filepath.Join(path, key+".json"))
	if err != nil || string(after) != string(deadline) {
		t.Fatal("migration altered original provider deadline")
	}
	if _, err := os.Stat(filepath.Join(path, key+".lock")); err != nil {
		t.Fatal("legacy mutex inode removed")
	}
	var saved admissionConfig
	if err := a.read("configuration.json", &saved); err != nil || saved.Version != "shared-egress-admission-v2" || saved.Concurrency != 1 || saved.Interval != 2*time.Second || saved.HostLimit != 10000 {
		t.Fatalf("upgrade changed limits: %+v %v", saved, err)
	}
	var delay *AdmissionDelay
	if _, err := a.Acquire(admissionContext(t, time.Second), "held.example.com"); !errors.As(err, &delay) {
		t.Fatalf("migration bypassed original hold: %v", err)
	}
}

func TestNeverDispatchedOrphanMutexCanBeReclaimed(t *testing.T) {
	a, path := smallHostIndex(t, 1, 2)
	occupied := acquireTest(t, a, "occupied.example.com")
	defer occupied.Release()
	host := differentHost("occupied.example.com")
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	if _, err := a.Acquire(ctx, host); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("expected occupied-slot cancellation: %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, deadlineKey(host)+".json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("request cannot dispatch before its deadline is recorded")
	}
	if _, err := os.Stat(filepath.Join(path, deadlineKey(host)+".lock")); err != nil {
		t.Fatal("waiting host did not reserve index capacity")
	}
	ctx2, cancel2 := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel2()
	if _, err := a.Acquire(ctx2, "third.example.com"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("orphan prevented index reuse: %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, deadlineKey(host)+".lock")); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("never-dispatched orphan retained at capacity")
	}
}
