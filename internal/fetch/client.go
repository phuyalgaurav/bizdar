package fetch

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"mime"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

var ErrPolicy = errors.New("metadata origin has no approved access profile")
var ErrBodyLimit = errors.New("response body exceeds capture limit")
var ErrBudgetSettlement = errors.New("acquisition budget settlement failed")
var ErrArtifactCapture = errors.New("acquisition artifact publication failed")

type Ledger interface {
	Reserve(context.Context, platform.BudgetReservation) error
	Settle(context.Context, string, int64, int64) error
}

// Profile permits only metadata inspection. It does not grant dataset reuse rights.
// The operator must approve API access/robots applicability before shipping it.
type Profile struct {
	Origin             string   `json:"origin"`
	Rule               string   `json:"rule"`
	EvidenceURL        string   `json:"evidence_url"`
	DiscoveryFamily    string   `json:"discovery_family,omitempty"`
	DiscoveryOrigin    string   `json:"discovery_origin,omitempty"`
	DiscoveryCountries []string `json:"discovery_countries,omitempty"`
}

type Config struct {
	BudgetID        string
	MaxBodyBytes    int64
	Timeout         time.Duration
	MinHostInterval time.Duration
	Concurrency     int
	Profiles        []Profile
	Observe         func(TransferEvent)
	SharedStateDir  string
	WebPageLimit    int
	WebRefreshUTC   string
}

// PreviewApproval is produced by the trusted source-policy engine after parsing
// captured metadata. It authorizes one bounded candidate preview, not business
// admission or a verified official website. Redirects retain this same scope.
type PreviewApproval struct {
	Rule        string    `json:"rule"`
	EvidenceRef string    `json:"evidence_ref"`
	Origins     []string  `json:"origins"`
	ValidUntil  time.Time `json:"valid_until"`
	Format      string    `json:"format"`
}

type requestPolicy struct {
	kind           string
	accept         string
	mimes          map[string]bool
	profile        func(*url.URL) (Profile, bool)
	maxBodyBytes   int64
	timeout        time.Duration
	before         func(*url.URL) error
	reserveAttempt func(context.Context, *url.URL, string) error
}

type Hop struct {
	URL           string `json:"url"`
	Status        int    `json:"status"`
	ReservationID string `json:"reservation_id"`
	BodyBytes     int64  `json:"body_bytes"`
	PolicyRule    string `json:"policy_rule"`
}

type Capture struct {
	RequestedURL string            `json:"requested_url"`
	SourceURL    string            `json:"source_url"`
	CapturedAt   time.Time         `json:"captured_at"`
	MIMEType     string            `json:"mime_type"`
	Artifact     platform.Artifact `json:"artifact"`
	Hops         []Hop             `json:"hops"`
}

type hostState struct {
	active chan struct{}
	next   time.Time
}

// Client enforces local controls and, when SharedStateDir is configured, shared
// POSIX-runtime host/global admission. Shared SQL budgets remain authoritative.
// Transports outside this API are not covered. Ledger access is serialized
// because the common Go client owns a dedicated, non-concurrent pgx connection.
type Client struct {
	cfg         Config
	ledger      Ledger
	store       *platform.ArtifactStore
	profiles    map[string]Profile
	slots       chan struct{}
	mu          sync.Mutex
	ledgerMu    sync.Mutex
	observerMu  sync.Mutex
	hosts       map[string]*hostState
	transport   http.RoundTripper
	admission   *SharedAdmission
	domainStore *domainPageStore
	domainMu    sync.Mutex
	domainPages map[string]domainPageState
}

// HostSchedule is acquisition state for a single controller/cycle, not a
// cross-process lock. Restoring it preserves spacing and Retry-After after a
// checkpointed worker restart; independent cycles still need shared admission.
func (c *Client) HostSchedule() map[string]time.Time {
	c.mu.Lock()
	defer c.mu.Unlock()
	result := map[string]time.Time{}
	for host, state := range c.hosts {
		result[host] = state.next
	}
	return result
}

func (c *Client) RestoreHostSchedule(schedule map[string]time.Time) error {
	if len(schedule) > 1024 {
		return errors.New("host schedule exceeds capacity")
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	if len(c.hosts) != 0 {
		return errors.New("host schedule requires an unused controller")
	}
	for host, next := range schedule {
		u, err := ParseURL("https://" + net.JoinHostPort(host, "443"))
		if err != nil || u.Hostname() != host || u.Path != "" || u.RawQuery != "" || next.IsZero() {
			return errors.New("invalid host schedule")
		}
	}
	for host, next := range schedule {
		c.hosts[host] = &hostState{active: make(chan struct{}, 1), next: next}
	}
	return nil
}

func New(cfg Config, ledger Ledger, store *platform.ArtifactStore) (*Client, error) {
	today := time.Now().UTC().Format("2006-01-02")
	if cfg.WebRefreshUTC == "" {
		cfg.WebRefreshUTC = today
	}
	refresh, refreshErr := time.Parse("2006-01-02", cfg.WebRefreshUTC)
	if refreshErr != nil || refresh.Format("2006-01-02") != cfg.WebRefreshUTC || cfg.WebRefreshUTC > today {
		return nil, errors.New("invalid frozen web refresh date")
	}
	if cfg.WebPageLimit == 0 {
		cfg.WebPageLimit = 8
	}
	if !pageCeiling(cfg.WebPageLimit) {
		return nil, errors.New("web page limit must be 8, 20 or 50")
	}
	if ledger == nil || store == nil || cfg.BudgetID == "" || cfg.MaxBodyBytes < 1 ||
		cfg.MaxBodyBytes > 8<<20 || cfg.Timeout <= 0 || cfg.Timeout > time.Minute ||
		cfg.Concurrency < 1 || cfg.Concurrency > 32 || cfg.MinHostInterval < 2*time.Second {
		return nil, errors.New("invalid metadata fetch configuration")
	}
	c := &Client{cfg: cfg, ledger: ledger, store: store, profiles: map[string]Profile{},
		slots: make(chan struct{}, cfg.Concurrency), hosts: map[string]*hostState{}}
	for _, p := range cfg.Profiles {
		u, err := ParseURL(p.Origin)
		if err != nil || u.Path != "" || u.RawQuery != "" || p.Rule == "" || p.EvidenceURL == "" {
			return nil, errors.New("invalid metadata access profile")
		}
		if _, err := ParseURL(p.EvidenceURL); err != nil {
			return nil, errors.New("invalid access evidence URL")
		}
		if p.DiscoveryFamily != "" && p.DiscoveryFamily != "ckan" {
			return nil, errors.New("unsupported approved catalog discovery family")
		}
		if len(p.DiscoveryCountries) > 100 || len(p.DiscoveryCountries) > 0 && p.DiscoveryFamily == "" {
			return nil, errors.New("invalid approved discovery country scope")
		}
		for _, country := range p.DiscoveryCountries {
			if len(country) != 2 || country[0] < 'A' || country[0] > 'Z' || country[1] < 'A' || country[1] > 'Z' {
				return nil, errors.New("invalid approved discovery country scope")
			}
		}
		key := u.Scheme + "://" + u.Host
		if _, exists := c.profiles[key]; exists {
			return nil, errors.New("duplicate metadata access profile")
		}
		c.profiles[key] = p
	}
	if cfg.SharedStateDir != "" {
		var err error
		c.admission, err = NewSharedAdmission(cfg.SharedStateDir, cfg.Concurrency, cfg.MinHostInterval)
		if err != nil {
			return nil, err
		}
	}
	if c.admission != nil {
		var err error
		c.domainStore, err = newDomainPageStore(c.admission, c.cfg.WebRefreshUTC)
		if err != nil {
			c.admission.Close()
			return nil, err
		}
	}
	for _, p := range cfg.Profiles {
		if p.DiscoveryOrigin != "" {
			u, err := ParseURL(p.DiscoveryOrigin)
			if err != nil || u.Path != "" || u.RawQuery != "" || u.String() != p.DiscoveryOrigin || p.DiscoveryFamily != "ckan" {
				if c.admission != nil {
					c.Close()
				}
				return nil, errors.New("invalid catalog discovery origin alias")
			}
			if _, ok := c.profiles[p.DiscoveryOrigin]; !ok {
				if c.admission != nil {
					c.Close()
				}
				return nil, errors.New("catalog discovery alias requires a separately approved origin")
			}
		}
	}
	c.transport = &http.Transport{
		Proxy: nil, DialContext: publicDial, DisableCompression: true,
		DisableKeepAlives: true, ForceAttemptHTTP2: false,
		MaxResponseHeaderBytes: 64 << 10, TLSHandshakeTimeout: 10 * time.Second,
		ResponseHeaderTimeout: cfg.Timeout,
	}
	return c, nil
}

// Close requires all requests to have stopped. It releases this client's root
// descriptor, never another client's locks or the caller-owned artifact store.
func (c *Client) Close() error {
	var err error
	if c.domainStore != nil {
		err = c.domainStore.Close()
	}
	if c.admission != nil {
		err = errors.Join(err, c.admission.Close())
	}
	return err
}

func uuid() string {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		panic(err)
	}
	b[6] = b[6]&15 | 64
	b[8] = b[8]&63 | 128
	h := hex.EncodeToString(b[:])
	return h[:8] + "-" + h[8:12] + "-" + h[12:16] + "-" + h[16:20] + "-" + h[20:]
}

func wait(ctx context.Context, d time.Duration) error {
	if d <= 0 {
		return ctx.Err()
	}
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-timer.C:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

func (c *Client) acquire(ctx context.Context, host string) (func(), error) {
	c.mu.Lock()
	h := c.hosts[host]
	if h == nil {
		if len(c.hosts) >= 1024 {
			c.mu.Unlock()
			return nil, errors.New("host state capacity reached")
		}
		h = &hostState{active: make(chan struct{}, 1)}
		c.hosts[host] = h
	}
	c.mu.Unlock()
	select {
	case h.active <- struct{}{}:
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	c.mu.Lock()
	delay := time.Until(h.next)
	c.mu.Unlock()
	if err := wait(ctx, delay); err != nil {
		<-h.active
		return nil, err
	}
	select {
	case c.slots <- struct{}{}:
	case <-ctx.Done():
		<-h.active
		return nil, ctx.Err()
	}
	return func() { <-c.slots; <-h.active }, nil
}

func (c *Client) backoff(host, value string) time.Time {
	delay := time.Minute
	if seconds, err := strconv.ParseInt(value, 10, 32); err == nil && seconds >= 0 {
		delay = time.Duration(seconds) * time.Second
	} else if date, err := http.ParseTime(value); err == nil {
		delay = time.Until(date)
	}
	if delay < c.cfg.MinHostInterval {
		delay = c.cfg.MinHostInterval
	}
	// Retain the provider's full cooldown; a long wait is cancelled by the caller.
	c.mu.Lock()
	defer c.mu.Unlock()
	h := c.hosts[host]
	if time.Now().Add(delay).After(h.next) {
		h.next = time.Now().Add(delay)
	}
	return h.next
}

func (c *Client) settle(id string, requests, bytes int64) error {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	c.ledgerMu.Lock()
	defer c.ledgerMu.Unlock()
	return c.ledger.Settle(ctx, id, requests, bytes)
}

func (c *Client) hop(ctx context.Context, u *url.URL, p Profile, policy requestPolicy, bodyLimit int64) (result Capture, next string, err error) {
	release, err := c.acquire(ctx, u.Hostname())
	if err != nil {
		return result, "", err
	}
	defer release()
	var shared *SharedLease
	if c.admission != nil {
		shared, err = c.admission.Acquire(ctx, u.Hostname())
		if err != nil {
			return result, "", err
		}
		defer func() { err = errors.Join(err, shared.Release()) }()
	}
	if _, ok := policy.profile(u); !ok {
		return result, "", ErrPolicy
	}
	// Recheck after admission waits and before spending either the SQL budget
	// or the domain allowance. Put checks again if headroom changes during I/O.
	if err := c.store.CheckCapacity(bodyLimit); err != nil {
		return result, "", fmt.Errorf("%w: %w", ErrArtifactCapture, err)
	}
	id := uuid()
	r := platform.BudgetReservation{SchemaVersion: "1.0", ReservationID: id, BudgetID: c.cfg.BudgetID,
		RequestAllowance: 1, ByteAllowance: bodyLimit + 1, Accounting: "conservative",
		Extensions: map[string]any{"acquisition.kind": policy.kind, "acquisition.url": u.String(), "acquisition.policy_rule": p.Rule}}
	c.ledgerMu.Lock()
	err = c.ledger.Reserve(ctx, r)
	c.ledgerMu.Unlock()
	if err != nil {
		return result, "", fmt.Errorf("budget admission: %w", err)
	}
	result = Capture{RequestedURL: u.String(), SourceURL: u.String(),
		Hops: []Hop{{URL: u.String(), ReservationID: id, PolicyRule: p.Rule}}}
	observation := TransferEvent{ReservationID: id, Kind: policy.kind, Stage: "reserved"}
	c.emit(observation)
	defer func() { observation.Stage = "hop_finished"; c.emit(observation) }()

	settleUnsent := func() error {
		if err := c.settle(id, 0, 0); err != nil {
			return fmt.Errorf("%w: %w", ErrBudgetSettlement, err)
		}
		observation.Settled = true
		return nil
	}
	if policy.reserveAttempt != nil {
		if err := policy.reserveAttempt(ctx, u, id); err != nil {
			return result, "", errors.Join(err, settleUnsent())
		}
	}
	// Unknown spending retains the entire allowance on transport failure/crash.
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return result, "", errors.Join(err, settleUnsent())
	}
	request.Header.Set("User-Agent", "Bizdar/0.1 (bounded public catalog metadata)")
	if policy.kind == "business_html" {
		request.Header.Set("User-Agent", "Bizdar/0.1 (bounded public research)")
	}
	request.Header.Set("Accept", policy.accept)
	request.Header.Set("Accept-Encoding", "identity")
	if _, ok := policy.profile(u); !ok {
		return result, "", errors.Join(ErrPolicy, settleUnsent())
	}
	// Set the next start relative to actual dispatch. Database admission may
	// have taken longer than the host interval while this host was held.
	c.mu.Lock()
	c.hosts[u.Hostname()].next = time.Now().Add(c.cfg.MinHostInterval)
	c.mu.Unlock()
	if shared != nil {
		shared.markDispatched()
	}
	response, err := c.transport.RoundTrip(request)
	if err != nil {
		return result, "", fmt.Errorf("metadata transport: %w", err)
	}
	defer response.Body.Close()
	observation.Status = response.StatusCode
	observation.Stage = "headers"
	var retryAt time.Time
	if response.StatusCode == 429 || response.StatusCode == 503 {
		until := c.backoff(u.Hostname(), response.Header.Get("Retry-After"))
		retryAt = until
		if shared != nil {
			if err := shared.Backoff(until); err != nil {
				return result, "", err
			}
		}
	}
	c.emit(observation)
	progress := &observedReader{reader: response.Body, event: &observation, emit: c.emit}
	data, readErr := io.ReadAll(io.LimitReader(progress, bodyLimit+1))
	closeErr := response.Body.Close()
	result.CapturedAt = time.Now().UTC()
	result.Hops[0].Status = response.StatusCode
	result.Hops[0].BodyBytes = int64(len(data))
	if err := errors.Join(readErr, closeErr); err != nil {
		// Truncation/connection loss cannot establish complete spending. Leave
		// the full reservation held, just as for a transport failure or crash.
		return result, "", err
	}
	if shared != nil {
		shared.markComplete()
	}
	observation.Complete = int64(len(data)) <= bodyLimit
	settleErr := c.settle(id, 1, int64(len(data)))
	if settleErr != nil {
		return result, "", fmt.Errorf("%w: %w", ErrBudgetSettlement, settleErr)
	}
	observation.Settled = true
	if int64(len(data)) > bodyLimit {
		return result, "", ErrBodyLimit
	}
	if response.Header.Get("Content-Encoding") != "" && response.Header.Get("Content-Encoding") != "identity" {
		return result, "", errors.New("compressed metadata is deferred; decoded bounds not implemented")
	}
	switch response.StatusCode {
	case 301, 302, 303, 307, 308:
		location, err := response.Location()
		if err != nil {
			return result, "", err
		}
		return result, location.String(), nil
	}
	if response.StatusCode != http.StatusOK {
		return result, "", &HTTPStatusError{Status: response.StatusCode, Kind: policy.kind, RetryAt: retryAt}
	}
	result.MIMEType, _, err = mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || !policy.mimes[result.MIMEType] && !(policy.kind == "catalog_metadata" && strings.HasSuffix(result.MIMEType, "+json")) {
		return result, "", errors.New("response MIME type is not permitted for this acquisition kind")
	}
	result.Artifact, err = c.store.Put(bytes.NewReader(data), bodyLimit)
	if err != nil {
		return result, "", fmt.Errorf("%w: %w", ErrArtifactCapture, err)
	}
	return result, "", err
}

func (c *Client) Get(ctx context.Context, raw string) (Capture, error) {
	return c.get(ctx, raw, requestPolicy{kind: "catalog_metadata", accept: "application/json, application/geo+json;q=0.9",
		mimes:   map[string]bool{"application/json": true, "application/geo+json": true},
		profile: func(u *url.URL) (Profile, bool) { p, ok := c.profiles[u.Scheme+"://"+u.Host]; return p, ok }})
}

// GetRDF uses the same public destination, origin, redirect, ledger and host
// admission as JSON catalog requests. Only the metadata representation differs.
func (c *Client) GetRDF(ctx context.Context, raw string) (Capture, error) {
	return c.get(ctx, raw, requestPolicy{kind: "catalog_rdf_metadata", accept: "application/rdf+xml, application/xml;q=0.9, text/xml;q=0.8",
		mimes:   map[string]bool{"application/rdf+xml": true, "application/xml": true, "text/xml": true},
		profile: func(u *url.URL) (Profile, bool) { p, ok := c.profiles[u.Scheme+"://"+u.Host]; return p, ok }})
}

func (c *Client) GetPreview(ctx context.Context, raw string, approval PreviewApproval) (Capture, error) {
	if approval.Rule == "" || approval.EvidenceRef == "" || !time.Now().Before(approval.ValidUntil) || len(approval.Origins) == 0 || len(approval.Origins) > 20 {
		return Capture{}, ErrPolicy
	}
	mimes := map[string]bool{}
	switch approval.Format {
	case "xlsx":
		mimes = map[string]bool{"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": true}
	case "csv":
		mimes = map[string]bool{"text/csv": true, "application/csv": true, "text/plain": true}
	case "json":
		mimes = map[string]bool{"application/json": true}
	case "jsonl":
		mimes = map[string]bool{"application/x-ndjson": true, "application/ndjson": true, "text/plain": true}
	case "geojson":
		mimes = map[string]bool{"application/geo+json": true, "application/json": true}
	default:
		return Capture{}, ErrPolicy
	}
	// Public file stores commonly use a generic download MIME. Only the
	// explicitly approved format parser may accept these captured bytes; MIME
	// never substitutes for document/row validation or permits execution.
	mimes["application/octet-stream"] = true
	origins := map[string]bool{}
	for _, origin := range approval.Origins {
		u, err := ParseURL(origin)
		if err != nil || u.Path != "" || u.RawQuery != "" || u.String() != origin {
			return Capture{}, ErrPolicy
		}
		origins[origin] = true
	}
	return c.get(ctx, raw, requestPolicy{kind: "distribution_preview", accept: "text/csv, application/json, application/geo+json, application/x-ndjson, text/plain",
		mimes: mimes, profile: func(u *url.URL) (Profile, bool) {
			origin := u.Scheme + "://" + u.Host
			return Profile{Origin: origin, Rule: approval.Rule, EvidenceURL: approval.EvidenceRef}, origins[origin] && time.Now().Before(approval.ValidUntil)
		}})
}

func (c *Client) get(ctx context.Context, raw string, policy requestPolicy) (Capture, error) {
	timeout := c.cfg.Timeout
	if policy.timeout > 0 {
		timeout = min(timeout, policy.timeout)
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	var hops []Hop
	requested := raw
	seen := map[string]bool{}
	remaining := c.cfg.MaxBodyBytes
	if policy.maxBodyBytes > 0 {
		remaining = min(remaining, policy.maxBodyBytes)
	}
	previousScheme := ""
	for redirects := 0; redirects <= 3; redirects++ {
		u, err := ParseURL(raw)
		if err != nil {
			return Capture{RequestedURL: requested, Hops: hops}, err
		}
		if previousScheme == "https" && u.Scheme == "http" {
			return Capture{RequestedURL: requested, Hops: hops}, ErrDestination
		}
		previousScheme = u.Scheme
		p, ok := policy.profile(u)
		if !ok {
			return Capture{RequestedURL: requested, Hops: hops}, fmt.Errorf("%w: %s", ErrPolicy, u.Scheme+"://"+u.Host)
		}
		if seen[u.String()] {
			return Capture{RequestedURL: requested, Hops: hops}, errors.New("redirect loop")
		}
		seen[u.String()] = true
		if policy.before != nil {
			if err := policy.before(u); err != nil {
				return Capture{RequestedURL: requested, Hops: hops}, err
			}
		}
		capture, next, err := c.hop(ctx, u, p, policy, remaining)
		for _, hop := range capture.Hops {
			remaining -= hop.BodyBytes
		}
		hops = append(hops, capture.Hops...)
		capture.RequestedURL, capture.Hops = requested, hops
		if err != nil || next == "" {
			return capture, err
		}
		raw = next
	}
	return Capture{RequestedURL: requested, Hops: hops}, errors.New("redirect ceiling reached")
}
