package fetch

// Expired host index entries may be reclaimed only under their OS mutex. Every
// claimant fences the opened inode against the current directory entry before
// admission: a waiter referencing an unlinked old mutex must retry the new one.
import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"time"
)

const hostReclaimBatch = 64

// The configuration lock is held by the constructor. Existing v1 callers hold a
// global slot throughout dispatch, Backoff and Release. Lock every slot before
// changing the protocol; a waiting old caller fails its final config check.
// All deadlines, provider holds, domain-page state and SQL budgets stay intact.
func (a *SharedAdmission) upgradeHostLocks() error {
	slots := make([]*os.File, 0, a.config.Concurrency)
	defer func() {
		for _, f := range slots {
			_ = unlockFile(f)
		}
	}()
	for i := 0; i < a.config.Concurrency; i++ {
		f, err := a.openRegular(fmt.Sprintf("slot-%02d.lock", i))
		if err != nil {
			return err
		}
		locked, err := tryLock(f)
		if err != nil || !locked {
			f.Close()
			return errors.Join(err, errors.New("shared host lock upgrade requires idle outbound slots"))
		}
		slots = append(slots, f)
	}
	return a.write("configuration.json", a.config)
}

// Returns an exclusive current host mutex. GC may unlink an expired mutex
// between open and flock, so validation under the allocation lock is mandatory.
func (a *SharedAdmission) hostLock(ctx context.Context, key string) (*os.File, error) {
	for {
		file, err := a.allocateHost(ctx, key)
		if err != nil {
			return nil, err
		}
		for {
			if err := ctx.Err(); err != nil {
				file.Close()
				return nil, err
			}
			locked, err := tryLock(file)
			if err != nil {
				file.Close()
				return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
			}
			if locked {
				break
			}
			if err := wait(ctx, 25*time.Millisecond); err != nil {
				file.Close()
				return nil, err
			}
		}
		current, err := a.currentHostLock(ctx, key, file)
		if err != nil {
			unlockFile(file)
			return nil, err
		}
		if current {
			return file, nil
		}
		if err := unlockFile(file); err != nil {
			return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
		}
	}
}

func (a *SharedAdmission) currentHostLock(ctx context.Context, key string, file *os.File) (bool, error) {
	allocation, err := a.lock(ctx, "configuration.lock")
	if err != nil {
		return false, err
	}
	defer unlockFile(allocation)
	if err := a.checkConfig(); err != nil {
		return false, err
	}
	opened, err := file.Stat()
	if err != nil {
		return false, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	current, err := a.root.Lstat(key + ".lock")
	if errors.Is(err, os.ErrNotExist) {
		return false, nil
	}
	if err != nil {
		return false, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	return os.SameFile(opened, current), nil
}

func (a *SharedAdmission) allocateHost(ctx context.Context, key string) (*os.File, error) {
	allocation, err := a.lock(ctx, "configuration.lock")
	if err != nil {
		return nil, err
	}
	defer unlockFile(allocation)
	if err := a.checkConfig(); err != nil {
		return nil, err
	}
	if _, err := a.root.Lstat(key + ".lock"); err == nil {
		return a.openRegular(key + ".lock")
	} else if !errors.Is(err, os.ErrNotExist) {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	dir, err := a.root.Open(".")
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	maximum := 2*a.config.HostLimit + 64
	entries, readErr := dir.ReadDir(maximum)
	dir.Close()
	if readErr != nil && !errors.Is(readErr, io.EOF) {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, readErr)
	}
	if len(entries) >= maximum {
		return nil, fmt.Errorf("%w: shared state directory capacity reached", ErrAdmissionStore)
	}
	count := 0
	for _, entry := range entries {
		if strings.HasPrefix(entry.Name(), "host-") && strings.HasSuffix(entry.Name(), ".lock") {
			count++
		}
	}
	if count >= a.config.HostLimit {
		removed, err := a.reclaimHosts(ctx, entries)
		if err != nil {
			return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
		}
		count -= removed
	}
	if count >= a.config.HostLimit {
		return nil, fmt.Errorf("%w: shared live host capacity reached", ErrAdmissionStore)
	}
	// Creating the mutex while allocation is serialized reserves index capacity
	// before a claimant waits for a global outbound slot.
	file, err := a.openRegular(key + ".lock")
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrAdmissionStore, err)
	}
	return file, nil
}

// Allocation is serialized; active requests retain their host mutexes. Only a
// valid expired deadline, or a never-dispatched orphan mutex, may be removed.
func (a *SharedAdmission) reclaimHosts(ctx context.Context, entries []os.DirEntry) (removed int, err error) {
	for _, entry := range entries {
		if err := ctx.Err(); err != nil {
			return removed, err
		}
		name := entry.Name()
		if !strings.HasPrefix(name, "host-") || !strings.HasSuffix(name, ".lock") {
			continue
		}
		key := strings.TrimSuffix(name, ".lock")
		digest, err := hex.DecodeString(strings.TrimPrefix(key, "host-"))
		if err != nil || len(digest) != sha256.Size {
			return removed, errors.New("invalid host mutex key")
		}
		file, err := a.openRegular(name)
		if err != nil {
			return removed, err
		}
		locked, err := tryLock(file)
		if err != nil {
			file.Close()
			return removed, err
		}
		if !locked {
			file.Close()
			continue
		}
		err = func() error {
			defer unlockFile(file)
			var saved hostDeadline
			err := a.read(key+".json", &saved)
			if err == nil {
				expected := sha256.Sum256([]byte(saved.Host))
				if saved.Version != "host-egress-deadline-v1" || saved.Host == "" || saved.NotBefore.IsZero() || key != "host-"+hex.EncodeToString(expected[:]) {
					return errors.New("invalid host deadline provenance")
				}
				if saved.NotBefore.After(time.Now()) {
					return nil
				}
				if err := a.root.Remove(key + ".json"); err != nil {
					return err
				}
			} else if !errors.Is(err, os.ErrNotExist) {
				return err
			}
			if err := a.root.Remove(name); err != nil {
				return err
			}
			removed++
			return nil
		}()
		if err != nil {
			return removed, err
		}
		if removed >= hostReclaimBatch {
			break
		}
	}
	if removed > 0 {
		dir, err := a.root.Open(".")
		if err != nil {
			return removed, err
		}
		defer dir.Close()
		if err := dir.Sync(); err != nil {
			return removed, err
		}
	}
	return removed, nil
}
