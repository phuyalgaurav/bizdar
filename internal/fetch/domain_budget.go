package fetch

// Domain page reservations are acquisition state, not another monetary ledger.
// SQL still owns request/byte budgets. A durable increment precedes dispatch;
// crashes retain the possible attempt rather than refunding uncertain work.
import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/netip"
	"net/url"
	"os"
	"strings"
	"time"

	"golang.org/x/net/publicsuffix"
)

const domainGrouping = "publicsuffix-v0.58.0-d6c92f1bbb7433e5db7b8405c25d4035fb8ff376"
const maxDomainScopes = 10000

type domainPageConfig struct {
	Version   string `json:"version"`
	Grouping  string `json:"grouping"`
	Refresh   string `json:"refresh"`
	MaxScopes int    `json:"max_scopes"`
}

var ErrDomainState = errors.New("domain page allowance state unavailable")

type DomainLimitError struct {
	Domain, RefreshUTC string
	Ceiling, Reserved  int
}

func (e *DomainLimitError) Error() string {
	return fmt.Sprintf("domain page allowance exhausted: %s refresh %s (%d/%d)", e.Domain, e.RefreshUTC, e.Reserved, e.Ceiling)
}
func (e *DomainLimitError) NextRefresh() time.Time {
	day, _ := time.Parse("2006-01-02", e.RefreshUTC)
	return day.AddDate(0, 0, 1)
}

type domainPageState struct {
	Version    string    `json:"version"`
	Domain     string    `json:"domain"`
	RefreshUTC string    `json:"refresh_utc"`
	Ceiling    int       `json:"ceiling"`
	Reserved   int       `json:"reserved"`
	UpdatedAt  time.Time `json:"updated_at"`
}
type DomainAttempt struct {
	Version       string `json:"version"`
	Domain        string `json:"domain"`
	RefreshUTC    string `json:"refresh_utc"`
	Ceiling       int    `json:"ceiling"`
	Ordinal       int    `json:"ordinal"`
	ReservationID string `json:"reservation_id"`
}

func pageCeiling(limit int) bool { return limit == 8 || limit == 20 || limit == 50 }

// WebDomain returns the resource-counter scope of a public URL. It does not
// establish website ownership or authorize fetching any other origin.
func WebDomain(raw string) (string, error) {
	u, err := ParseURL(raw)
	if err != nil {
		return "", err
	}
	return pageDomain(u)
}

// Registrable-domain grouping includes PSL private suffixes: sibling tenants
// remain separate while www, locations and ordinary corporate subdomains share.
// A public IP is its own scope. Unknown suffixes are grouped conservatively;
// grouping does not verify ownership or authorize an unapproved origin.
func pageDomain(u *url.URL) (string, error) {
	host := u.Hostname()
	if ip, err := netip.ParseAddr(host); err == nil {
		if !PublicIP(ip) {
			return "", ErrDestination
		}
		return ip.Unmap().String(), nil
	}
	domain, err := publicsuffix.EffectiveTLDPlusOne(host)
	if err != nil {
		// An approved public suffix root can itself serve a public site.
		// Give that exact host a scope; this is not ownership verification.
		if host != "" {
			return strings.ToLower(host), nil
		}
		return "", ErrDestination
	}
	return strings.ToLower(domain), nil
}

func nextDomainPage(saved domainPageState, domain string, maxPages int, now time.Time, reservationID, refreshUTC string) (domainPageState, DomainAttempt, error) {
	today := now.UTC().Format("2006-01-02")
	refresh, refreshErr := time.Parse("2006-01-02", refreshUTC)
	if refreshErr != nil || refresh.Format("2006-01-02") != refreshUTC || refreshUTC > today {
		return saved, DomainAttempt{}, ErrDomainState
	}
	if !pageCeiling(maxPages) || domain == "" || reservationID == "" {
		return saved, DomainAttempt{}, ErrDomainState
	}
	if saved.Version == "" && saved != (domainPageState{}) {
		return saved, DomainAttempt{}, ErrDomainState
	}
	if saved.Version != "" {
		date, err := time.Parse("2006-01-02", saved.RefreshUTC)
		if saved.Version != "domain-page-state-v1" || saved.Domain != domain || err != nil || date.Format("2006-01-02") != saved.RefreshUTC || !pageCeiling(saved.Ceiling) || saved.Reserved < 0 || saved.Reserved > saved.Ceiling || saved.Ceiling == 20 && saved.Reserved < 9 || saved.Ceiling == 50 && saved.Reserved < 21 || saved.UpdatedAt.IsZero() || saved.UpdatedAt.UTC().Format("2006-01-02") < saved.RefreshUTC || saved.UpdatedAt.UTC().Format("2006-01-02") > today || saved.RefreshUTC > refreshUTC {
			return saved, DomainAttempt{}, ErrDomainState
		}
	}
	if saved.Version == "" || saved.RefreshUTC < refreshUTC {
		// Only the current daily refresh can start new work. A previously
		// reserved refresh may resume after midnight without resetting count.
		if refreshUTC != today {
			return saved, DomainAttempt{}, ErrDomainState
		}
		saved = domainPageState{Version: "domain-page-state-v1", Domain: domain, RefreshUTC: refreshUTC, Ceiling: 8, UpdatedAt: now.UTC()}
	}
	if saved.Reserved >= maxPages {
		return saved, DomainAttempt{}, &DomainLimitError{Domain: domain, RefreshUTC: refreshUTC, Ceiling: maxPages, Reserved: saved.Reserved}
	}
	if saved.Reserved >= saved.Ceiling {
		if saved.Ceiling == 8 {
			saved.Ceiling = 20
		} else if saved.Ceiling == 20 {
			saved.Ceiling = 50
		}
	}
	saved.Reserved++
	saved.UpdatedAt = now.UTC()
	return saved, DomainAttempt{Version: "domain-page-attempt-v1", Domain: domain, RefreshUTC: refreshUTC, Ceiling: saved.Ceiling, Ordinal: saved.Reserved, ReservationID: reservationID}, nil
}

type domainPageStore struct {
	parent, state *SharedAdmission
	refreshUTC    string
}

func newDomainPageStore(parent *SharedAdmission, refreshUTC string) (*domainPageStore, error) {
	name := "domain-pages"
	if err := parent.root.Mkdir(name, 0700); err != nil && !errors.Is(err, os.ErrExist) {
		return nil, fmt.Errorf("%w: %w", ErrDomainState, err)
	}
	info, err := parent.root.Lstat(name)
	if err != nil || !info.IsDir() || info.Mode().Perm()&0077 != 0 {
		return nil, fmt.Errorf("%w: private directory required", ErrDomainState)
	}
	root, err := parent.root.OpenRoot(name)
	if err != nil {
		return nil, fmt.Errorf("%w: %w", ErrDomainState, err)
	}
	// Reuse the existing confined, bounded JSON/lock/write helpers. This child
	// stores only page counters and never makes separate network-admission choices.
	d := &domainPageStore{parent: parent, state: &SharedAdmission{root: root}, refreshUTC: refreshUTC}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	lock, err := d.state.lock(ctx, "allocation.lock")
	if err != nil {
		root.Close()
		return nil, err
	}
	defer unlockFile(lock)
	expected := domainPageConfig{Version: "domain-page-config-v1", Grouping: domainGrouping, Refresh: "frozen-utc-cycle-before-dispatch-v1", MaxScopes: maxDomainScopes}
	var saved domainPageConfig
	if err = d.state.read("configuration.json", &saved); errors.Is(err, os.ErrNotExist) {
		dir, e := root.Open(".")
		if e != nil {
			root.Close()
			return nil, e
		}
		entries, e := dir.ReadDir(16)
		dir.Close()
		if e != nil || len(entries) >= 16 {
			root.Close()
			return nil, fmt.Errorf("%w: initialization file limit", ErrDomainState)
		}
		for _, entry := range entries {
			if entry.Name() == "allocation.lock" {
				continue
			}
			// No counter could have been admitted before the first policy
			// committed. Abandoned atomic-write temporaries are not history.
			if !strings.HasPrefix(entry.Name(), ".incoming-") || !entry.Type().IsRegular() {
				root.Close()
				return nil, fmt.Errorf("%w: missing configuration requires repair", ErrDomainState)
			}
		}
		err = d.state.write("configuration.json", expected)
	} else if err == nil && saved != expected {
		err = errors.New("domain grouping/refresh policy differs; quiescent rollout required")
	}
	if err != nil {
		root.Close()
		return nil, fmt.Errorf("%w: %w", ErrDomainState, err)
	}
	return d, nil
}
func (d *domainPageStore) Close() error { return d.state.Close() }

func (d *domainPageStore) reserve(ctx context.Context, domain string, maxPages int, now time.Time, reservationID string) (DomainAttempt, error) {
	h := sha256.Sum256([]byte(domain))
	key := "domain-" + hex.EncodeToString(h[:])
	if err := ctx.Err(); err != nil {
		return DomainAttempt{}, err
	}
	allocation, err := d.state.lock(ctx, "allocation.lock")
	if err != nil {
		return DomainAttempt{}, fmt.Errorf("%w: %w", ErrDomainState, err)
	}
	expected := domainPageConfig{Version: "domain-page-config-v1", Grouping: domainGrouping, Refresh: "frozen-utc-cycle-before-dispatch-v1", MaxScopes: maxDomainScopes}
	var configuration domainPageConfig
	if err = d.state.read("configuration.json", &configuration); err != nil || configuration != expected {
		unlockFile(allocation)
		return DomainAttempt{}, fmt.Errorf("%w: namespace configuration changed/unavailable", ErrDomainState)
	}
	if _, err = d.state.root.Lstat(key + ".lock"); errors.Is(err, os.ErrNotExist) {
		dir, e := d.state.root.Open(".")
		if e != nil {
			unlockFile(allocation)
			return DomainAttempt{}, e
		}
		entries, e := dir.ReadDir(2*maxDomainScopes + 16)
		dir.Close()
		count := 0
		for _, entry := range entries {
			if strings.HasPrefix(entry.Name(), "domain-") && strings.HasSuffix(entry.Name(), ".lock") {
				count++
			}
		}
		if e != nil || count >= maxDomainScopes || len(entries) >= 2*maxDomainScopes+16 {
			unlockFile(allocation)
			return DomainAttempt{}, fmt.Errorf("%w: domain index capacity", ErrDomainState)
		}
		// Publish an initial counter before its permanent lock file. If the
		// lock later exists without its state, fail instead of resetting it.
		if _, e := d.state.root.Lstat(key + ".json"); e == nil {
			var orphan domainPageState
			readErr := d.state.read(key+".json", &orphan)
			if readErr != nil || orphan.Version != "domain-page-state-v1" || orphan.Domain != domain || orphan.Reserved != 0 || orphan.Ceiling != 8 {
				unlockFile(allocation)
				return DomainAttempt{}, fmt.Errorf("%w: nonzero or invalid orphan requires repair", ErrDomainState)
			}
			if _, _, e := nextDomainPage(orphan, domain, maxPages, now, reservationID, d.refreshUTC); e != nil {
				unlockFile(allocation)
				return DomainAttempt{}, e
			}
			// A canonical zero counter is the interrupted initialization cut
			// point. Recreate its never-published lock without erasing history.
		} else if !errors.Is(e, os.ErrNotExist) {
			unlockFile(allocation)
			return DomainAttempt{}, fmt.Errorf("%w: unavailable counter requires repair", ErrDomainState)
		} else {
			initial, _, e := nextDomainPage(domainPageState{}, domain, maxPages, now, reservationID, d.refreshUTC)
			if e != nil {
				unlockFile(allocation)
				return DomainAttempt{}, e
			}
			initial.Reserved = 0
			initial.Ceiling = 8
			if e = d.state.write(key+".json", initial); e != nil {
				unlockFile(allocation)
				return DomainAttempt{}, d.parent.halt(e)
			}
		}
	} else if err != nil {
		unlockFile(allocation)
		return DomainAttempt{}, fmt.Errorf("%w: %w", ErrDomainState, err)
	}
	lockFile, err := d.state.openRegular(key + ".lock")
	unlockErr := unlockFile(allocation)
	if err != nil || unlockErr != nil {
		if lockFile != nil {
			lockFile.Close()
		}
		return DomainAttempt{}, fmt.Errorf("%w: %w", ErrDomainState, errors.Join(err, unlockErr))
	}
	defer unlockFile(lockFile)
	for {
		if err := ctx.Err(); err != nil {
			return DomainAttempt{}, err
		}
		locked, e := tryLock(lockFile)
		if e != nil {
			return DomainAttempt{}, e
		}
		if locked {
			break
		}
		if e = wait(ctx, 25*time.Millisecond); e != nil {
			return DomainAttempt{}, e
		}
	}
	var saved domainPageState
	if err = d.state.read(key+".json", &saved); err != nil {
		return DomainAttempt{}, fmt.Errorf("%w: %w", ErrDomainState, err)
	}
	if saved.Version == "" {
		return DomainAttempt{}, ErrDomainState
	}
	saved, attempt, err := nextDomainPage(saved, domain, maxPages, now, reservationID, d.refreshUTC)
	if err != nil {
		return attempt, err
	}
	confirmation, err := d.parent.lock(ctx, "configuration.lock")
	if err != nil {
		return DomainAttempt{}, err
	}
	if err = d.parent.checkConfig(); err != nil {
		unlockFile(confirmation)
		return DomainAttempt{}, err
	}
	writeErr := d.state.write(key+".json", saved)
	unlockErr = unlockFile(confirmation)
	if err = errors.Join(writeErr, unlockErr); err != nil {
		return DomainAttempt{}, d.parent.halt(fmt.Errorf("%w: %w", ErrDomainState, err))
	}
	return attempt, nil
}
