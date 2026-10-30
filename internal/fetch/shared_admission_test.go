package fetch

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

func sharedFixture(t *testing.T, concurrency int) (*SharedAdmission, string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "egress")
	a, err := NewSharedAdmission(path, concurrency, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { a.Close() })
	return a, path
}
func admissionContext(t *testing.T, d time.Duration) context.Context {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), d)
	t.Cleanup(cancel)
	return ctx
}
func acquireTest(t *testing.T, a *SharedAdmission, host string) *SharedLease {
	t.Helper()
	l, err := a.Acquire(admissionContext(t, 5*time.Second), host)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { l.Release() })
	return l
}

func TestSharedAdmissionLimitsAcrossIndependentControllers(t *testing.T) {
	a, path := sharedFixture(t, 2)
	b, err := NewSharedAdmission(path, 2, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer b.Close()
	first := acquireTest(t, a, "example.com")
	second := acquireTest(t, b, "other.example.com")
	if _, err := b.Acquire(admissionContext(t, 100*time.Millisecond), "third.example.com"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("global cap bypass: %v", err)
	}
	if _, err := b.Acquire(admissionContext(t, 100*time.Millisecond), "example.com"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("host active cap bypass: %v", err)
	}
	if err := second.Release(); err != nil {
		t.Fatal(err)
	}
	third := acquireTest(t, b, "third.example.com")
	third.Release()
	first.Release()
	// An unsent reservation/attempt need not penalize the host on normal release.
	again := acquireTest(t, b, "example.com")
	if err := again.Release(); err != nil {
		t.Fatal(err)
	}
	if err := again.Release(); err != nil {
		t.Fatal("lease release is not idempotent")
	}
}

func TestSharedHostSpacingBackoffAndUncertainTransferSurviveNewController(t *testing.T) {
	a, path := sharedFixture(t, 2)
	b, err := NewSharedAdmission(path, 2, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer b.Close()
	l := acquireTest(t, a, "example.com")
	l.markDispatched()
	start := l.dispatchedAt
	l.markComplete()
	l.Release()
	again, err := b.Acquire(admissionContext(t, 3*time.Second), "example.com")
	if err != nil {
		t.Fatal(err)
	}
	if time.Since(start) < 2*time.Second {
		t.Fatal("cross-controller start spacing disappeared")
	}
	again.Release()
	var delay *AdmissionDelay
	l = acquireTest(t, a, "backoff.example.com")
	l.markDispatched()
	until := time.Now().Add(3 * time.Hour)
	if err := l.Backoff(until); err != nil {
		t.Fatal(err)
	}
	l.markComplete()
	l.Release()
	_, err = b.Acquire(admissionContext(t, time.Second), "backoff.example.com")
	if !errors.As(err, &delay) || delay.Until.Before(until) {
		t.Fatalf("Retry-After disappeared: %v", err)
	}
	l = acquireTest(t, a, "uncertain.example.com")
	l.markDispatched()
	floor := l.uncertainUntil
	l.Release()
	_, err = b.Acquire(admissionContext(t, time.Second), "uncertain.example.com")
	if !errors.As(err, &delay) || delay.Until.Before(floor) {
		t.Fatalf("uncertain transfer granted fresh host: %v", err)
	}
}

func TestSharedAdmissionRejectsAmbiguousIncompatibleAndUnsafeState(t *testing.T) {
	a, path := sharedFixture(t, 1)
	if other, err := NewSharedAdmission(path, 2, 2*time.Second); err == nil {
		other.Close()
		t.Fatal("worker silently raised shared concurrency")
	}
	if _, err := a.Acquire(context.Background(), "example.com"); !errors.Is(err, ErrAdmissionStore) {
		t.Fatal("unbounded acquisition accepted")
	}
	if _, err := a.Acquire(admissionContext(t, time.Second), "127.0.0.1"); !errors.Is(err, ErrDestination) {
		t.Fatal("private host accepted")
	}
	hash := sha256.Sum256([]byte("example.com"))
	name := "host-" + hex.EncodeToString(hash[:]) + ".json"
	if err := os.WriteFile(filepath.Join(path, name), []byte(`{"version":"host-egress-deadline-v1","host":"example.com","not_before":"2000-01-01T00:00:00Z","not_before":"2001-01-01T00:00:00Z"}`), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := a.Acquire(admissionContext(t, time.Second), "example.com"); !errors.Is(err, ErrAdmissionStore) {
		t.Fatalf("ambiguous host deadline accepted: %v", err)
	}
	os.Remove(filepath.Join(path, name))
	outside := filepath.Join(t.TempDir(), "outside.json")
	os.WriteFile(outside, []byte("private contents"), 0600)
	if err := os.Symlink(outside, filepath.Join(path, name)); err != nil {
		t.Fatal(err)
	}
	if _, err := a.Acquire(admissionContext(t, time.Second), "example.com"); !errors.Is(err, ErrAdmissionStore) {
		t.Fatal("host deadline followed symlink")
	}
	body, _ := os.ReadFile(outside)
	if string(body) != "private contents" {
		t.Fatal("outside state modified")
	}
	if err := os.WriteFile(filepath.Join(path, "configuration.json"), []byte(`{}`), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := a.Acquire(admissionContext(t, time.Second), "other.example.com"); !errors.Is(err, ErrAdmissionStore) {
		t.Fatal("changed limits ignored")
	}
	link := filepath.Join(t.TempDir(), "link")
	os.Symlink(path, link)
	if other, err := NewSharedAdmission(link, 1, 2*time.Second); err == nil {
		other.Close()
		t.Fatal("symlink control root accepted")
	}
	public := filepath.Join(t.TempDir(), "public")
	os.Mkdir(public, 0755)
	if other, err := NewSharedAdmission(public, 1, 2*time.Second); err == nil {
		other.Close()
		t.Fatal("public control root accepted")
	}
}

func TestSharedHostIndexIsBounded(t *testing.T) {
	a, _ := sharedFixture(t, 1)
	a.config.HostLimit = 1
	if err := a.write("configuration.json", a.config); err != nil {
		t.Fatal(err)
	}
	l := acquireTest(t, a, "example.com")
	if err := l.Backoff(time.Now().Add(time.Hour)); err != nil {
		t.Fatal(err)
	}
	l.Release()
	if _, err := a.Acquire(admissionContext(t, time.Second), "other.example.com"); !errors.Is(err, ErrAdmissionStore) || !strings.Contains(err.Error(), "capacity") {
		t.Fatalf("shared host index grew beyond cap: %v", err)
	}
}

func TestSharedAdmissionCrashHelper(t *testing.T) {
	if os.Getenv("BIZDAR_ADMISSION_HELPER") != "1" {
		return
	}
	concurrency := 1
	if value := os.Getenv("BIZDAR_ADMISSION_CONCURRENCY"); value != "" {
		var err error
		concurrency, err = strconv.Atoi(value)
		if err != nil {
			t.Fatal(err)
		}
	}
	host := os.Getenv("BIZDAR_ADMISSION_HOST")
	if host == "" {
		host = "crashed.example.com"
	}
	a, err := NewSharedAdmission(os.Getenv("BIZDAR_ADMISSION_PATH"), concurrency, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	l, err := a.Acquire(ctx, host)
	if err != nil {
		t.Fatal(err)
	}
	l.markDispatched()
	if os.Getenv("BIZDAR_ADMISSION_BACKOFF") == "1" {
		if err := l.Backoff(time.Now().Add(time.Hour)); err != nil {
			t.Fatal(err)
		}
	}
	data, _ := json.Marshal(map[string]any{"until": l.uncertainUntil})
	if err := os.WriteFile(os.Getenv("BIZDAR_ADMISSION_READY"), data, 0600); err != nil {
		t.Fatal(err)
	}
	select {} // Parent sends SIGKILL; no deferred cleanup can run.
}

func TestSharedAdmissionRecoversOSLocksButRetainsDeadlineAfterSIGKILL(t *testing.T) {
	for _, backoff := range []string{"0", "1"} {
		t.Run(backoff, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "egress")
			ready := filepath.Join(t.TempDir(), "ready.json")
			command := exec.Command(os.Args[0], "-test.run=^TestSharedAdmissionCrashHelper$")
			command.Env = append(os.Environ(), "BIZDAR_ADMISSION_HELPER=1", "BIZDAR_ADMISSION_PATH="+path, "BIZDAR_ADMISSION_READY="+ready, "BIZDAR_ADMISSION_BACKOFF="+backoff)
			output := &strings.Builder{}
			command.Stdout, command.Stderr = output, output
			if err := command.Start(); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() {
				if command.ProcessState == nil {
					command.Process.Kill()
					command.Wait()
				}
			})
			deadline := time.Now().Add(10 * time.Second)
			var data []byte
			for time.Now().Before(deadline) {
				if b, err := os.ReadFile(ready); err == nil {
					data = b
					break
				}
				time.Sleep(10 * time.Millisecond)
			}
			if data == nil {
				command.Process.Kill()
				command.Wait()
				t.Fatalf("helper did not acquire: %s", output.String())
			}
			if err := command.Process.Kill(); err != nil {
				t.Fatal(err)
			}
			if err := command.Wait(); err == nil {
				t.Fatal("helper exited without kill")
			}
			a, err := NewSharedAdmission(path, 1, 2*time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer a.Close()
			// The dead worker's global slot is available to a different host immediately.
			l := acquireTest(t, a, "healthy.example.com")
			l.Release()
			_, err = a.Acquire(admissionContext(t, time.Second), "crashed.example.com")
			var delay *AdmissionDelay
			if !errors.As(err, &delay) {
				t.Fatalf("killed request lost durable host deadline: %v", err)
			}
			if backoff == "1" && time.Until(delay.Until) < 59*time.Minute {
				t.Fatal("observed cooldown lost at SIGKILL")
			}
			var recorded struct {
				Until time.Time `json:"until"`
			}
			if err := json.Unmarshal(data, &recorded); err != nil {
				t.Fatal(err)
			}
			if delay.Until.Before(recorded.Until) {
				t.Fatal("crash shortened uncertain-request deadline")
			}
		})
	}
}

func TestConfiguredClientsShareRetryAfterBeforeReservingNewBudget(t *testing.T) {
	base, _ := newTestClient(t, 128)
	cfg := base.cfg
	cfg.SharedStateDir = filepath.Join(t.TempDir(), "egress")
	cfg.MinHostInterval = 2 * time.Second
	first, err := New(cfg, base.ledger, base.store)
	if err != nil {
		t.Fatal(err)
	}
	defer first.Close()
	secondBase, secondLedger := newTestClient(t, 128)
	second, err := New(cfg, secondLedger, secondBase.store)
	if err != nil {
		t.Fatal(err)
	}
	defer second.Close()
	calls := 0
	first.transport = roundTrip(func(*http.Request) (*http.Response, error) {
		calls++
		return response(429, "{}", http.Header{"Retry-After": []string{"600"}}), nil
	})
	if _, err := first.Get(context.Background(), "https://example.com/"); err == nil {
		t.Fatal("429 was a successful capture")
	}
	second.transport = roundTrip(func(*http.Request) (*http.Response, error) { calls++; return response(200, "{}", nil), nil })
	_, err = second.Get(context.Background(), "https://example.com/")
	var delay *AdmissionDelay
	if !errors.As(err, &delay) || time.Until(delay.Until) < 599*time.Second {
		t.Fatalf("shared Retry-After ignored: %v", err)
	}
	if calls != 1 || len(secondLedger.reservations) != 0 {
		t.Fatal("cooling host reserved/dispatched in another controller")
	}
	if _, err := second.Get(context.Background(), "https://other.example.com/"); err != nil {
		t.Fatal("cooling host stalled healthy host", err)
	}
	if calls != 2 || len(secondLedger.reservations) != 1 {
		t.Fatal("healthy host not admitted exactly once")
	}
}

func TestDurableDeadlineFailureHaltsSharedAdmissionUntilExplicitRepair(t *testing.T) {
	a, path := sharedFixture(t, 1)
	l := acquireTest(t, a, "example.com")
	name := filepath.Join(path, l.key+".json")
	if err := os.Remove(name); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(name, 0700); err != nil {
		t.Fatal(err)
	}
	if err := l.Release(); !errors.Is(err, ErrAdmissionStore) {
		t.Fatal("failed durable write was hidden")
	}
	if _, err := a.Acquire(admissionContext(t, time.Second), "healthy.example.com"); !errors.Is(err, ErrAdmissionStore) {
		t.Fatal("state failure did not halt other shared callers")
	}
	if reopened, err := NewSharedAdmission(path, 1, 2*time.Second); err == nil {
		reopened.Close()
		t.Fatal("constructor automatically cleared egress halt")
	}
	if _, err := os.Stat(filepath.Join(path, "halted-configuration.json")); err != nil {
		t.Fatal("old limits not retained for repair")
	}
}

func TestEightProcessesShareEightGlobalSlotsAndOneActivePerHost(t *testing.T) {
	a, path := sharedFixture(t, 8)
	commands := []*exec.Cmd{}
	readyPaths := []string{}
	stop := func() {
		for _, command := range commands {
			if command.ProcessState == nil {
				command.Process.Kill()
				command.Wait()
			}
		}
	}
	t.Cleanup(stop)
	for i := range 8 {
		ready := filepath.Join(t.TempDir(), "ready.json")
		command := exec.Command(os.Args[0], "-test.run=^TestSharedAdmissionCrashHelper$")
		command.Env = append(os.Environ(), "BIZDAR_ADMISSION_HELPER=1", "BIZDAR_ADMISSION_PATH="+path, "BIZDAR_ADMISSION_READY="+ready,
			"BIZDAR_ADMISSION_CONCURRENCY=8", "BIZDAR_ADMISSION_HOST=worker-"+strconv.Itoa(i)+".example.com")
		output := &strings.Builder{}
		command.Stdout, command.Stderr = output, output
		if err := command.Start(); err != nil {
			t.Fatal(err)
		}
		commands = append(commands, command)
		readyPaths = append(readyPaths, ready)
	}
	deadline := time.Now().Add(10 * time.Second)
	for _, ready := range readyPaths {
		observed := false
		for time.Now().Before(deadline) {
			if _, err := os.Stat(ready); err == nil {
				observed = true
				break
			}
			time.Sleep(10 * time.Millisecond)
		}
		if !observed {
			t.Fatal("one of eight processes never acquired its global slot")
		}
	}
	if _, err := a.Acquire(admissionContext(t, 150*time.Millisecond), "ninth.example.com"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("ninth process exceeded the shared eight-slot ceiling: %v", err)
	}
	if _, err := a.Acquire(admissionContext(t, 150*time.Millisecond), "worker-0.example.com"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("same host entered concurrently: %v", err)
	}
	if err := commands[3].Process.Kill(); err != nil {
		t.Fatal(err)
	}
	if err := commands[3].Wait(); err == nil {
		t.Fatal("worker was not killed")
	}
	// SIGKILL frees exactly that OS slot; the surviving seven keep theirs.
	replacement := acquireTest(t, a, "ninth.example.com")
	if _, err := a.Acquire(admissionContext(t, 150*time.Millisecond), "tenth.example.com"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("crash reset other processes' active slots: %v", err)
	}
	replacement.Release()
}

func TestSharedHaltSerializesWithConfigurationCreation(t *testing.T) {
	a, path := sharedFixture(t, 1)
	lock, err := a.lock(admissionContext(t, time.Second), "configuration.lock")
	if err != nil {
		t.Fatal(err)
	}
	defer unlockFile(lock)
	finished := make(chan error, 1)
	go func() { finished <- a.halt(errors.New("injected durable write error")) }()
	select {
	case err := <-finished:
		t.Fatalf("halt bypassed the configuration lock: %v", err)
	case <-time.After(50 * time.Millisecond):
	}
	if _, err := os.Stat(filepath.Join(path, "halted-configuration.json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("halt mutated configuration while another creator held its lock")
	}
	if err := unlockFile(lock); err != nil {
		t.Fatal(err)
	}
	select {
	case err := <-finished:
		if !errors.Is(err, ErrAdmissionStore) {
			t.Fatal("halt lost failure cause")
		}
	case <-time.After(5 * time.Second):
		t.Fatal("halt never resumed after configuration lock release")
	}
	if reopened, err := NewSharedAdmission(path, 1, 2*time.Second); err == nil {
		reopened.Close()
		t.Fatal("constructor reset a serialized halt")
	}
}
