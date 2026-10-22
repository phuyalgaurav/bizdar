package fetch

import (
	"context"
	"fmt"
	"net/url"
	"strings"
	"time"
)

// WebApproval grants scoped public read-only capture; identity, reuse and
// contact eligibility remain independent. Fetched content cannot grant access.
type WebApproval struct {
	Rule        string    `json:"rule"`
	EvidenceURL string    `json:"evidence_url"`
	Origins     []string  `json:"origins"`
	ValidUntil  time.Time `json:"valid_until"`
}

type WebCapture struct {
	Version        string          `json:"version"`
	RobotsPolicy   string          `json:"robots_policy"`
	Capture        Capture         `json:"capture"`
	DomainAttempts []DomainAttempt `json:"domain_attempts"`
}

// HTTPStatusError reports an actual server response, with the full Retry-After
// already persisted by the ordinary admission path for 429/503.
type HTTPStatusError struct {
	Status  int
	Kind    string
	RetryAt time.Time
}

func (e *HTTPStatusError) Error() string {
	kind := "metadata"
	if e.Kind == "business_html" {
		kind = "web"
	}
	return fmt.Sprintf("%s HTTP status %d", kind, e.Status)
}

func (a WebApproval) Validate() error {
	_, err := a.profile()
	return err
}

func (a WebApproval) profile() (func(*url.URL) (Profile, bool), error) {
	if a.Rule == "" || !time.Now().Before(a.ValidUntil) || len(a.Origins) == 0 || len(a.Origins) > 20 {
		return nil, ErrPolicy
	}
	if _, err := ParseURL(a.EvidenceURL); err != nil {
		return nil, ErrPolicy
	}
	origins := map[string]bool{}
	for _, origin := range a.Origins {
		u, err := ParseURL(origin)
		if err != nil || u.Path != "" || u.RawQuery != "" || u.String() != origin || origins[origin] {
			return nil, ErrPolicy
		}
		origins[origin] = true
	}
	return func(u *url.URL) (Profile, bool) {
		origin := u.Scheme + "://" + u.Host
		return Profile{Origin: origin, Rule: a.Rule, EvidenceURL: a.EvidenceURL}, origins[origin] && time.Now().Before(a.ValidUntil)
	}, nil
}

// GetPage uses shared public DNS/redirect/admission/budget/body controls.
// Robots directives are not a fetch gate by explicit user instruction.
// It never requests robots.txt or derives cooldowns from its content. Actual
// server errors/blocks still fail, and 429/503 keep ordinary durable backoff.
func (c *Client) GetPage(ctx context.Context, raw string, approval WebApproval) (WebCapture, error) {
	result := WebCapture{Version: "public-web-capture-v2", RobotsPolicy: "not-enforced-user-instruction-v1", DomainAttempts: []DomainAttempt{}}
	profile, err := approval.profile()
	if err != nil {
		return result, err
	}
	policy := requestPolicy{kind: "business_html", accept: "text/html, application/xhtml+xml;q=0.9, text/plain;q=0.8",
		mimes:   map[string]bool{"text/html": true, "application/xhtml+xml": true, "text/plain": true},
		profile: profile, maxBodyBytes: 2 << 20, timeout: 15 * time.Second,
		before: func(u *url.URL) error {
			if strings.Contains(u.Path, "\\") {
				return ErrDestination
			}
			for _, part := range strings.Split(u.Path, "/") {
				if part == "." || part == ".." {
					return ErrDestination
				}
			}
			return nil
		},
	}
	policy.reserveAttempt = func(ctx context.Context, u *url.URL, reservationID string) error {
		domain, err := pageDomain(u)
		if err != nil {
			return err
		}
		var attempt DomainAttempt
		now := time.Now()
		if c.domainStore != nil {
			attempt, err = c.domainStore.reserve(ctx, domain, c.cfg.WebPageLimit, now, reservationID)
		} else {
			c.domainMu.Lock()
			if c.domainPages == nil {
				c.domainPages = map[string]domainPageState{}
			}
			if _, ok := c.domainPages[domain]; !ok && len(c.domainPages) >= 10000 {
				err = ErrDomainState
			} else {
				var next domainPageState
				next, attempt, err = nextDomainPage(c.domainPages[domain], domain, c.cfg.WebPageLimit, now, reservationID, c.cfg.WebRefreshUTC)
				if err == nil {
					c.domainPages[domain] = next
				}
			}
			c.domainMu.Unlock()
		}
		if err == nil {
			result.DomainAttempts = append(result.DomainAttempts, attempt)
		}
		return err
	}
	result.Capture, err = c.get(ctx, raw, policy)
	return result, err
}
