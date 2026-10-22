package fetch

// Shared admission is for cooperating processes on one POSIX runtime sharing a
// private local filesystem. OS locks govern active outbound work; durable host
// deadlines survive SIGKILL. It is neither a queue nor a replacement budget
// ledger. Remote/NFS filesystems and independent state roots are not equivalent.
import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"strings"
	"sync"
	"syscall"
	"time"
)

var ErrAdmissionStore = errors.New("shared egress state unavailable or incompatible")

type AdmissionDelay struct{ Until time.Time }

func (e *AdmissionDelay) Error() string {
	return "shared host cooldown until " + e.Until.UTC().Format(time.RFC3339Nano)
}

type admissionConfig struct {
	Version     string        `json:"version"`
	Concurrency int           `json:"concurrency"`
	Interval    time.Duration `json:"interval_ns"`
	HostLimit   int           `json:"host_limit"`
}
type hostDeadline struct {
	Version   string    `json:"version"`
	Host      string    `json:"host"`
	NotBefore time.Time `json:"not_before"`
}

type SharedAdmission struct {
	root   *os.Root
	config admissionConfig
}

func NewSharedAdmission(path string, concurrency int, interval time.Duration) (*SharedAdmission, error) {
	if concurrency < 1 || concurrency > 32 || interval < 2*time.Second || interval > time.Hour {
		return nil, fmt.Errorf("%w: invalid limits", ErrAdmissionStore)
	}
	if err := os.MkdirAll(path, 0700); err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	info, err := os.Lstat(path)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	if !info.IsDir() || info.Mode().Perm()&0077 != 0 {
		return nil, fmt.Errorf("%w: state root must be a private directory, not a symlink", ErrAdmissionStore)
	}
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	a := &SharedAdmission{root: root, config: admissionConfig{Version: "shared-egress-admission-v1", Concurrency: concurrency, Interval: interval, HostLimit: 10000}}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	lock, err := a.lock(ctx, "configuration.lock")
	if err != nil {
		root.Close()
		return nil, err
	}
	defer unlockFile(lock)
	if _, err := root.Lstat("halted-configuration.json"); err == nil || !errors.Is(err, os.ErrNotExist) {
		root.Close()
		return nil, fmt.Errorf("%w: shared egress is halted pending state repair", ErrAdmissionStore)
	}
	var saved admissionConfig
	if err = a.read("configuration.json", &saved); errors.Is(err, os.ErrNotExist) {
		err = a.write("configuration.json", a.config)
	} else if err == nil && saved != a.config {
		err = errors.New("shared egress limits differ; coordinated quiescent rollout required")
	}
	if err != nil {
		root.Close()
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	return a, nil
}
func (a *SharedAdmission) Close() error { return a.root.Close() }
func (a *SharedAdmission) openRegular(name string) (*os.File, error) {
	f, err := a.root.OpenFile(name, os.O_RDWR|os.O_CREATE|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0600)
	if err != nil {
		return nil, err
	}
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() {
		f.Close()
		return nil, errors.Join(err, errors.New("egress lock is not a regular file"))
	}
	return f, nil
}
func tryLock(f *os.File) (bool, error) {
	err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB)
	if errors.Is(err, syscall.EWOULDBLOCK) || errors.Is(err, syscall.EAGAIN) {
		return false, nil
	}
	return err == nil, err
}
func unlockFile(f *os.File) error {
	if f == nil {
		return nil
	}
	return errors.Join(syscall.Flock(int(f.Fd()), syscall.LOCK_UN), f.Close())
}
func (a *SharedAdmission) lock(ctx context.Context, name string) (*os.File, error) {
	f, err := a.openRegular(name)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	for {
		if err := ctx.Err(); err != nil {
			f.Close()
			return nil, err
		}
		ok, err := tryLock(f)
		if err != nil {
			f.Close()
			return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
		}
		if ok {
			return f, nil
		}
		if err := wait(ctx, 25*time.Millisecond); err != nil {
			f.Close()
			return nil, err
		}
	}
}
func (a *SharedAdmission) read(name string, value any) error {
	f, err := a.root.OpenFile(name, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return err
	}
	defer f.Close()
	info, err := f.Stat()
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() || info.Size() > 4096 {
		return errors.New("invalid shared egress state file")
	}
	data, err := io.ReadAll(io.LimitReader(f, 4097))
	if err != nil {
		return err
	}
	if len(data) > 4096 {
		return errors.New("shared egress state exceeds limit")
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.DisallowUnknownFields()
	if err := d.Decode(value); err != nil {
		return err
	}
	canonical, err := json.Marshal(value)
	if err != nil {
		return err
	}
	if !bytes.Equal(bytes.TrimSpace(data), canonical) {
		return errors.New("noncanonical or ambiguous shared egress state")
	}
	return nil
}
func (a *SharedAdmission) write(name string, value any) (err error) {
	data, err := json.Marshal(value)
	if err != nil {
		return err
	}
	if len(data) > 4096 {
		return errors.New("shared egress state exceeds limit")
	}
	temp := ".incoming-" + uuid()
	f, err := a.root.OpenFile(temp, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer func() { f.Close(); _ = a.root.Remove(temp) }()
	if _, err = f.Write(append(data, '\n')); err != nil {
		return err
	}
	if err = f.Sync(); err != nil {
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if err = a.root.Rename(temp, name); err != nil {
		return err
	}
	dir, err := a.root.Open(".")
	if err != nil {
		return err
	}
	defer dir.Close()
	return dir.Sync()
}

// A failed durable deadline update halts future admission across this root.
// Preserve the old configuration for operator repair; constructors never
// silently recreate it while this latch exists.
func (a *SharedAdmission) halt(cause error) error {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	lock, lockErr := a.lock(ctx, "configuration.lock")
	if lockErr != nil {
		return fmt.Errorf("%w: %w", ErrAdmissionStore, errors.Join(cause, lockErr))
	}
	defer unlockFile(lock)
	var renameErr error
	if _, err := a.root.Lstat("halted-configuration.json"); errors.Is(err, os.ErrNotExist) {
		renameErr = a.root.Rename("configuration.json", "halted-configuration.json")
	} else if err != nil {
		renameErr = err
	}
	dir, openErr := a.root.Open(".")
	var syncErr error
	if openErr == nil {
		syncErr = dir.Sync()
		dir.Close()
	}
	return fmt.Errorf("%w: %w", ErrAdmissionStore, errors.Join(cause, renameErr, openErr, syncErr))
}
func (a *SharedAdmission) checkConfig() error {
	if _, err := a.root.Lstat("halted-configuration.json"); err == nil || !errors.Is(err, os.ErrNotExist) {
		return fmt.Errorf("%w: shared egress halted", ErrAdmissionStore)
	}
	var cfg admissionConfig
	if err := a.read("configuration.json", &cfg); err != nil || cfg != a.config {
		return fmt.Errorf("%w: %w", ErrAdmissionStore, errors.Join(err, errors.New("shared limits unavailable or changed")))
	}
	return nil
}

func (a *SharedAdmission) hostLock(ctx context.Context, key string) (*os.File, error) {
	// Limit the persistent host index as well as per-process memory. Allocation
	// is serialized briefly; no network work happens under this directory lock.
	allocation, err := a.lock(ctx, "configuration.lock")
	if err != nil {
		return nil, err
	}
	defer unlockFile(allocation)
	if err = a.checkConfig(); err != nil {
		return nil, err
	}
	name := key + ".lock"
	if _, err = a.root.Lstat(name); errors.Is(err, os.ErrNotExist) {
		dir, err := a.root.Open(".")
		if err != nil {
			return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
		}
		entries, readErr := dir.ReadDir(2*a.config.HostLimit + 64)
		dir.Close()
		if readErr != nil && !errors.Is(readErr, io.EOF) {
			return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, readErr)
		}
		if len(entries) >= 2*a.config.HostLimit+64 {
			return nil, fmt.Errorf("%w: shared state directory capacity reached", ErrAdmissionStore)
		}
		count := 0
		for _, entry := range entries {
			if strings.HasPrefix(entry.Name(), "host-") && strings.HasSuffix(entry.Name(), ".lock") {
				count++
			}
		}
		if count >= a.config.HostLimit {
			return nil, fmt.Errorf("%w: shared host capacity reached", ErrAdmissionStore)
		}
	} else if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	f, err := a.openRegular(name)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	return f, nil
}

type SharedLease struct {
	mu                                     sync.Mutex
	released                               bool
	releaseError                           error
	owner                                  *SharedAdmission
	host, key                              string
	hostLock, slot                         *os.File
	interval                               time.Duration
	dispatchedAt, cooldown, uncertainUntil time.Time
	dispatched, complete                   bool
}

func (a *SharedAdmission) Acquire(ctx context.Context, host string) (lease *SharedLease, err error) {
	u, e := ParseURL("https://" + net.JoinHostPort(host, "443"))
	if e != nil || u.Hostname() != host {
		return nil, ErrDestination
	}
	deadline, ok := ctx.Deadline()
	if !ok || time.Until(deadline) > time.Minute {
		return nil, fmt.Errorf("%w: bounded acquisition deadline required", ErrAdmissionStore)
	}
	h := sha256.Sum256([]byte(host))
	key := "host-" + hex.EncodeToString(h[:])
	hostFile, err := a.hostLock(ctx, key)
	if err != nil {
		return nil, err
	}
	lease = &SharedLease{owner: a, host: host, key: key, hostLock: hostFile, interval: a.config.Interval}
	defer func() {
		if err != nil {
			_ = unlockFile(lease.slot)
			_ = unlockFile(hostFile)
			lease = nil
		}
	}()
	for {
		if e := ctx.Err(); e != nil {
			return lease, e
		}
		locked, e := tryLock(hostFile)
		if e != nil {
			return lease, fmt.Errorf("%w: %w", ErrAdmissionStore, e)
		}
		if locked {
			break
		}
		if e = wait(ctx, 25*time.Millisecond); e != nil {
			return lease, e
		}
	}
	var state hostDeadline
	if e = a.read(key+".json", &state); e == nil {
		if state.Version != "host-egress-deadline-v1" || state.Host != host || state.NotBefore.IsZero() {
			return lease, fmt.Errorf("%w: invalid host deadline", ErrAdmissionStore)
		}
		if delay := time.Until(state.NotBefore); delay > 0 {
			if delay > 2*time.Second {
				return lease, &AdmissionDelay{Until: state.NotBefore}
			}
			if e := wait(ctx, delay); e != nil {
				return lease, e
			}
		}
	} else if !errors.Is(e, os.ErrNotExist) {
		return lease, fmt.Errorf("%w: %w", ErrAdmissionStore, e)
	}
	for lease.slot == nil {
		if e := ctx.Err(); e != nil {
			return lease, e
		}
		for i := 0; i < a.config.Concurrency; i++ {
			f, e := a.openRegular(fmt.Sprintf("slot-%02d.lock", i))
			if e != nil {
				return lease, fmt.Errorf("%w: %w", ErrAdmissionStore, e)
			}
			locked, e := tryLock(f)
			if e != nil {
				f.Close()
				return lease, fmt.Errorf("%w: %w", ErrAdmissionStore, e)
			}
			if locked {
				lease.slot = f
				break
			}
			f.Close()
		}
		if lease.slot == nil {
			if e := wait(ctx, 25*time.Millisecond); e != nil {
				return lease, e
			}
		}
	}
	// Serialize final admission with the halt/configuration lock. A concurrent
	// constructor cannot recreate limits between a failed write and its halt.
	confirmation, e := a.lock(ctx, "configuration.lock")
	if e != nil {
		return lease, e
	}
	if e = a.checkConfig(); e != nil {
		unlockFile(confirmation)
		return lease, e
	}
	// Written and fsynced before the caller may reserve/dispatch. A killed
	// process leaves the latest possible deadline plus spacing in place.
	lease.uncertainUntil = deadline.Add(a.config.Interval)
	writeErr := a.write(key+".json", hostDeadline{Version: "host-egress-deadline-v1", Host: host, NotBefore: lease.uncertainUntil})
	unlockErr := unlockFile(confirmation)
	if e = errors.Join(writeErr, unlockErr); e != nil {
		return lease, a.halt(e)
	}
	return lease, nil
}
func (l *SharedLease) markDispatched() { l.dispatched = true; l.dispatchedAt = time.Now() }
func (l *SharedLease) markComplete()   { l.complete = true }
func (l *SharedLease) Backoff(until time.Time) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.released {
		return fmt.Errorf("%w: released lease", ErrAdmissionStore)
	}
	if until.After(l.cooldown) {
		l.cooldown = until
	}
	next := l.uncertainUntil
	if l.cooldown.After(next) {
		next = l.cooldown
	}
	if err := l.owner.write(l.key+".json", hostDeadline{Version: "host-egress-deadline-v1", Host: l.host, NotBefore: next}); err != nil {
		return l.owner.halt(err)
	}
	return nil
}
func (l *SharedLease) Release() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.released {
		return l.releaseError
	}
	l.released = true
	next := l.uncertainUntil
	if !l.dispatched {
		next = time.Now()
	} else if l.complete {
		next = l.dispatchedAt.Add(l.interval)
	}
	if l.cooldown.After(next) {
		next = l.cooldown
	}
	err := l.owner.write(l.key+".json", hostDeadline{Version: "host-egress-deadline-v1", Host: l.host, NotBefore: next})
	if err != nil {
		err = l.owner.halt(err)
	}
	unlockErr := errors.Join(unlockFile(l.slot), unlockFile(l.hostLock))
	if err != nil || unlockErr != nil {
		l.releaseError = fmt.Errorf("%w: %w", ErrAdmissionStore, errors.Join(err, unlockErr))
		return l.releaseError
	}
	return nil
}
