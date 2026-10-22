package fetch

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

func TestPageDomainUsesPSLForCorporateAndPrivateTenantScopes(t *testing.T) {
	for raw, want := range map[string]string{
		"https://www.example.com/a": "example.com", "https://branch.example.com/b": "example.com",
		"https://one.firm.co.uk/": "firm.co.uk", "https://two.firm.co.uk/": "firm.co.uk",
		"https://one.example.com.au/": "example.com.au",
		"https://one.github.io/":      "one.github.io", "https://two.github.io/": "two.github.io",
		"https://8.8.8.8/": "8.8.8.8", "https://[2606:4700:4700::1111]/": "2606:4700:4700::1111",
	} {
		u, err := url.Parse(raw)
		if err != nil {
			t.Fatal(err)
		}
		got, err := pageDomain(u)
		if err != nil || got != want {
			t.Fatalf("%s group=%s want=%s err=%v", raw, got, want, err)
		}
	}
}

func TestDomainStageCountersNeverResetWhenProfileOrDayChanges(t *testing.T) {
	now := time.Date(2026, 10, 21, 12, 0, 0, 0, time.UTC)
	for _, maximum := range []int{8, 20, 50} {
		var state domainPageState
		for n := 1; n <= maximum; n++ {
			next, attempt, err := nextDomainPage(state, "example.com", maximum, now, fmt.Sprint(n), now.UTC().Format("2006-01-02"))
			if err != nil {
				t.Fatal(err)
			}
			state = next
			stage := 8
			if n > 8 {
				stage = 20
			}
			if n > 20 {
				stage = 50
			}
			if attempt.Ordinal != n || attempt.Ceiling != stage {
				t.Fatalf("stage reset: %+v", attempt)
			}
		}
		_, _, err := nextDomainPage(state, "example.com", maximum, now, "overflow", now.UTC().Format("2006-01-02"))
		var exhausted *DomainLimitError
		if !errors.As(err, &exhausted) || exhausted.NextRefresh() != time.Date(2026, 10, 22, 0, 0, 0, 0, time.UTC) {
			t.Fatal("missing terminal ceiling", err)
		}
		if maximum > 8 {
			if _, _, err := nextDomainPage(state, "example.com", 8, now, "other-branch", now.UTC().Format("2006-01-02")); !errors.As(err, &exhausted) {
				t.Fatal("lower profile reset count")
			}
		}
		_, _, err = nextDomainPage(state, "example.com", maximum, now.Add(24*time.Hour), "same-refresh-retry", now.UTC().Format("2006-01-02"))
		if !errors.As(err, &exhausted) {
			t.Fatal("midnight reset the same frozen refresh", err)
		}
		next, attempt, err := nextDomainPage(state, "example.com", maximum, now.Add(24*time.Hour), "next-day", now.Add(24*time.Hour).UTC().Format("2006-01-02"))
		if err != nil || attempt.Ordinal != 1 || next.Ceiling != 8 {
			t.Fatal("new day not bounded from baseline", err)
		}
		if _, _, err := nextDomainPage(next, "example.com", maximum, now, "clock-rollback", now.UTC().Format("2006-01-02")); !errors.Is(err, ErrDomainState) {
			t.Fatal("clock rollback reset scope")
		}
	}
}

func domainStoreFixture(t *testing.T) (*domainPageStore, string) {
	t.Helper()
	parent, path := sharedFixture(t, 8)
	store, err := newDomainPageStore(parent, time.Now().UTC().Format("2006-01-02"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { store.Close() })
	return store, path
}
func TestDomainStoreConcurrentControllersReserveExactlyOneGlobalSequence(t *testing.T) {
	first, path := domainStoreFixture(t)
	parent, err := NewSharedAdmission(path, 8, 2*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer parent.Close()
	second, err := newDomainPageStore(parent, time.Now().UTC().Format("2006-01-02"))
	if err != nil {
		t.Fatal(err)
	}
	defer second.Close()
	var wg sync.WaitGroup
	var mu sync.Mutex
	ordinals := []int{}
	blocked := 0
	for n := 0; n < 80; n++ {
		wg.Add(1)
		go func(n int) {
			defer wg.Done()
			store := first
			if n%2 == 0 {
				store = second
			}
			attempt, err := store.reserve(context.Background(), "example.com", 50, time.Now(), fmt.Sprint(n))
			mu.Lock()
			defer mu.Unlock()
			if err != nil {
				var exhausted *DomainLimitError
				if !errors.As(err, &exhausted) {
					t.Error(err)
				} else {
					blocked++
				}
				return
			}
			ordinals = append(ordinals, attempt.Ordinal)
		}(n)
	}
	wg.Wait()
	sort.Ints(ordinals)
	if len(ordinals) != 50 || blocked != 30 {
		t.Fatalf("admission count %d blocked %d", len(ordinals), blocked)
	}
	for i, n := range ordinals {
		if n != i+1 {
			t.Fatal("duplicate/reset ordinal", ordinals)
		}
	}
}

func TestDomainProcessReservationSurvivesIndependentRestart(t *testing.T) {
	if path := os.Getenv("BIZDAR_TEST_DOMAIN_PAGE_ROOT"); path != "" {
		parent, err := NewSharedAdmission(path, 8, 2*time.Second)
		if err != nil {
			t.Fatal(err)
		}
		defer parent.Close()
		store, err := newDomainPageStore(parent, time.Now().UTC().Format("2006-01-02"))
		if err != nil {
			t.Fatal(err)
		}
		defer store.Close()
		if os.Getenv("BIZDAR_TEST_DOMAIN_PAGE_SINGLE") == "1" {
			attempt, err := store.reserve(context.Background(), "example.com", 8, time.Now(), strconv.Itoa(os.Getpid()))
			var exhausted *DomainLimitError
			if errors.As(err, &exhausted) {
				fmt.Println("limit")
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			fmt.Println(attempt.Ordinal)
			return
		}
		for i := 0; i < 8; i++ {
			if _, err := store.reserve(context.Background(), "example.com", 8, time.Now(), fmt.Sprint(i)); err != nil {
				t.Fatal(err)
			}
		}
		fmt.Println("reserved")
		time.Sleep(time.Hour)
		return
	}
	store, path := domainStoreFixture(t)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestDomainProcessReservationSurvivesIndependentRestart$")
	cmd.Env = append(os.Environ(), "BIZDAR_TEST_DOMAIN_PAGE_ROOT="+path)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err = cmd.Start(); err != nil {
		t.Fatal(err)
	}
	line, err := bufio.NewReader(stdout).ReadString('\n')
	if err != nil || strings.TrimSpace(line) != "reserved" {
		cmd.Process.Kill()
		cmd.Wait()
		t.Fatalf("child readiness: %q %v", line, err)
	}
	if err = cmd.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	waited := cmd.Wait()
	var exited *exec.ExitError
	if !errors.As(waited, &exited) {
		t.Fatal("child did not terminate by SIGKILL", waited)
	}
	status, ok := exited.Sys().(syscall.WaitStatus)
	if !ok || status.Signal() != syscall.SIGKILL {
		t.Fatal("unexpected child termination", waited)
	}
	_, err = store.reserve(context.Background(), "example.com", 8, time.Now(), "replacement")
	var exhausted *DomainLimitError
	if !errors.As(err, &exhausted) || exhausted.Reserved != 8 {
		t.Fatalf("restart reset page count: %v", err)
	}
}

func TestIndependentProcessesCannotEachSpendASeparateDomainAllowance(t *testing.T) {
	_, path := domainStoreFixture(t)
	var wg sync.WaitGroup
	semaphore := make(chan struct{}, 4)
	var mu sync.Mutex
	ordinals := []int{}
	blocked := 0
	for n := 0; n < 12; n++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			semaphore <- struct{}{}
			defer func() { <-semaphore }()
			ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
			defer cancel()
			cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestDomainProcessReservationSurvivesIndependentRestart$")
			cmd.Env = append(os.Environ(), "BIZDAR_TEST_DOMAIN_PAGE_ROOT="+path, "BIZDAR_TEST_DOMAIN_PAGE_SINGLE=1")
			out, err := cmd.CombinedOutput()
			if err != nil {
				t.Errorf("child failed: %s %v", out, err)
				return
			}
			first := strings.SplitN(strings.TrimSpace(string(out)), "\n", 2)[0]
			mu.Lock()
			defer mu.Unlock()
			if first == "limit" {
				blocked++
				return
			}
			ordinal, err := strconv.Atoi(first)
			if err != nil {
				t.Error("invalid child result", string(out))
				return
			}
			ordinals = append(ordinals, ordinal)
		}()
	}
	wg.Wait()
	sort.Ints(ordinals)
	if len(ordinals) != 8 || blocked != 4 {
		t.Fatalf("independent process total=%v blocked=%d", ordinals, blocked)
	}
	for i, n := range ordinals {
		if n != i+1 {
			t.Fatal("reused ordinal", ordinals)
		}
	}
}

func TestDomainMissingCorruptOrMismatchedStateCannotResetAllowance(t *testing.T) {
	for _, kind := range []string{"missing", "duplicate_key", "unknown_field", "wrong_domain", "bad_stage", "clock_rollback"} {
		t.Run(kind, func(t *testing.T) {
			store, path := domainStoreFixture(t)
			now := time.Now()
			if _, err := store.reserve(context.Background(), "example.com", 8, now, "first"); err != nil {
				t.Fatal(err)
			}
			h := sha256.Sum256([]byte("example.com"))
			name := filepath.Join(path, "domain-pages", "domain-"+hex.EncodeToString(h[:])+".json")
			if kind == "missing" {
				if err := os.Remove(name); err != nil {
					t.Fatal(err)
				}
			} else {
				body, err := os.ReadFile(name)
				if err != nil {
					t.Fatal(err)
				}
				switch kind {
				case "duplicate_key":
					body = []byte(strings.Replace(string(body), `"reserved":1`, `"reserved":1,"reserved":0`, 1))
				case "unknown_field":
					body = []byte(strings.TrimSpace(string(body))[:len(strings.TrimSpace(string(body)))-1] + `,"reset":true}`)
				default:
					var state domainPageState
					if err := json.Unmarshal(body, &state); err != nil {
						t.Fatal(err)
					}
					if kind == "wrong_domain" {
						state.Domain = "other.example.com"
					}
					if kind == "bad_stage" {
						state.Ceiling = 20
					}
					if kind == "clock_rollback" {
						state.RefreshUTC = now.Add(24 * time.Hour).UTC().Format("2006-01-02")
						state.UpdatedAt = now.Add(24 * time.Hour)
					}
					body, _ = json.Marshal(state)
				}
				if err := os.WriteFile(name, body, 0600); err != nil {
					t.Fatal(err)
				}
			}
			if _, err := store.reserve(context.Background(), "example.com", 50, now, "must-not-reset"); !errors.Is(err, ErrDomainState) {
				t.Fatal("bad state granted another attempt", err)
			}
		})
	}
}

func TestDomainNamespacePolicyOrMissingConfigurationCannotResetCounters(t *testing.T) {
	for _, kind := range []string{"missing_config", "changed_grouping", "symlink"} {
		t.Run(kind, func(t *testing.T) {
			store, path := domainStoreFixture(t)
			if _, err := store.reserve(context.Background(), "example.com", 8, time.Now(), "first"); err != nil {
				t.Fatal(err)
			}
			config := filepath.Join(path, "domain-pages", "configuration.json")
			if kind == "missing_config" {
				if err := os.Remove(config); err != nil {
					t.Fatal(err)
				}
			} else if kind == "symlink" {
				if err := os.Remove(config); err != nil {
					t.Fatal(err)
				}
				if err := os.Symlink(filepath.Join(t.TempDir(), "outside"), config); err != nil {
					t.Fatal(err)
				}
			} else {
				body, err := os.ReadFile(config)
				if err != nil {
					t.Fatal(err)
				}
				var cfg domainPageConfig
				if err := json.Unmarshal(body, &cfg); err != nil {
					t.Fatal(err)
				}
				cfg.Grouping = "different-PSL-revision"
				body, _ = json.Marshal(cfg)
				if err := os.WriteFile(config, body, 0600); err != nil {
					t.Fatal(err)
				}
			}
			if replacement, err := newDomainPageStore(store.parent, time.Now().UTC().Format("2006-01-02")); err == nil {
				replacement.Close()
				t.Fatal("incompatible/missing policy silently reinitialized")
			}
		})
	}
}

func TestDomainWriteFailureHaltsFurtherSharedAdmission(t *testing.T) {
	store, path := domainStoreFixture(t)
	if _, err := store.reserve(context.Background(), "example.com", 8, time.Now(), "first"); err != nil {
		t.Fatal(err)
	}
	child := filepath.Join(path, "domain-pages")
	if err := os.Chmod(child, 0500); err != nil {
		t.Fatal(err)
	}
	defer os.Chmod(child, 0700)
	if _, err := store.reserve(context.Background(), "example.com", 8, time.Now(), "failed-write"); !errors.Is(err, ErrAdmissionStore) {
		t.Fatal("write failure did not halt admission", err)
	}
	if replacement, err := NewSharedAdmission(path, 8, 2*time.Second); err == nil {
		replacement.Close()
		t.Fatal("uncertain page counter allowed another controller")
	}
}

func TestDomainUnsentInitializationCrashCanResumeWithoutResettingAttempts(t *testing.T) {
	for _, offset := range []int{0, -1} {
		t.Run(fmt.Sprint(offset), func(t *testing.T) {
			store, _ := domainStoreFixture(t)
			now := time.Now()
			began := now.AddDate(0, 0, offset)
			store.refreshUTC = began.UTC().Format("2006-01-02")
			initial := domainPageState{Version: "domain-page-state-v1", Domain: "example.com", RefreshUTC: store.refreshUTC, Ceiling: 8, Reserved: 0, UpdatedAt: began.UTC()}
			hash := sha256.Sum256([]byte("example.com"))
			key := "domain-" + hex.EncodeToString(hash[:])
			// Exact persisted cut point: initial zero counter committed, lock file
			// not created. No request can have been dispatched before this point.
			if err := store.state.write(key+".json", initial); err != nil {
				t.Fatal(err)
			}
			attempt, err := store.reserve(context.Background(), "example.com", 8, now, "resumed")
			if err != nil || attempt.Ordinal != 1 || attempt.RefreshUTC != store.refreshUTC {
				t.Fatal("unsent initialization became unavailable or reset its refresh", attempt, err)
			}
		})
	}
}

func TestDomainNamespaceInitializationIgnoresOnlyAbandonedTemporaryFiles(t *testing.T) {
	parent, path := sharedFixture(t, 8)
	dir := filepath.Join(path, "domain-pages")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, ".incoming-interrupted-initial-config"), []byte("partial"), 0600); err != nil {
		t.Fatal(err)
	}
	store, err := newDomainPageStore(parent, time.Now().UTC().Format("2006-01-02"))
	if err != nil {
		t.Fatal("initial config interruption prevented restart", err)
	}
	defer store.Close()
	attempt, err := store.reserve(context.Background(), "example.com", 8, time.Now(), "first")
	if err != nil || attempt.Ordinal != 1 {
		t.Fatal("restarted namespace failed", err)
	}
}

func TestDomainNonzeroOrphanCannotBeTreatedAsUnsentInitialization(t *testing.T) {
	store, path := domainStoreFixture(t)
	if _, err := store.reserve(context.Background(), "example.com", 8, time.Now(), "first"); err != nil {
		t.Fatal(err)
	}
	hash := sha256.Sum256([]byte("example.com"))
	name := filepath.Join(path, "domain-pages", "domain-"+hex.EncodeToString(hash[:])+".lock")
	if err := os.Remove(name); err != nil {
		t.Fatal(err)
	}
	if _, err := store.reserve(context.Background(), "example.com", 50, time.Now(), "must-not-reset"); !errors.Is(err, ErrDomainState) {
		t.Fatal("nonzero orphan was reset", err)
	}
}
