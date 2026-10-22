package frontier

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"net/url"
	"path"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
	"golang.org/x/net/html"
)

const WebParserVersion = "static-navigation-v1"
const webCapacity = 256
const webLinksPerPage = 512

type WebEntry struct {
	URL      string `json:"url"`
	Parent   string `json:"parent"`
	Artifact string `json:"artifact_ref"`
	Depth    int    `json:"depth"`
	Priority int    `json:"priority"`
}

type WebDecision struct {
	Href   string `json:"href"`
	URL    string `json:"url,omitempty"`
	Reason string `json:"reason"`
}

// WebQueue is a bounded static-link baseline, not an identity decision or an
// adaptive evidence-gain policy. Fetched content can propose links, never origins.
type WebQueue struct {
	domain  string
	seed    string
	origins map[string]bool
	seen    map[string]bool
	shapes  map[string]int
	pending []WebEntry
}

func NewWeb(seed string, approval fetch.WebApproval) (*WebQueue, error) {
	if err := approval.Validate(); err != nil {
		return nil, err
	}
	domain, err := fetch.WebDomain(seed)
	if err != nil {
		return nil, err
	}
	q := &WebQueue{domain: domain, origins: map[string]bool{}, seen: map[string]bool{}, shapes: map[string]int{}}
	for _, origin := range approval.Origins {
		if scope, err := fetch.WebDomain(origin); err != nil || scope != domain {
			return nil, errors.New("web navigation approval must cover one domain scope")
		}
		q.origins[origin] = true
	}
	u, reason := q.normalize(seed)
	if reason != "" {
		return nil, fmt.Errorf("invalid web seed: %s", reason)
	}
	q.seed = u.String()
	q.seen[q.seed] = true
	q.shapes[webShape(u)] = 1
	q.pending = []WebEntry{{URL: q.seed, Priority: -1}}
	return q, nil
}

func (q *WebQueue) Pop() (WebEntry, bool) {
	if len(q.pending) == 0 {
		return WebEntry{}, false
	}
	e := q.pending[0]
	q.pending[0] = WebEntry{}
	q.pending = q.pending[1:]
	return e, true
}

func (q *WebQueue) Pending() []WebEntry { return append([]WebEntry{}, q.pending...) }

func (q *WebQueue) normalize(raw string) (*url.URL, string) {
	u, err := fetch.ParseURL(raw)
	if err != nil {
		return nil, "invalid_destination"
	}
	if !q.origins[Origin(u.String())] {
		return nil, "unapproved_origin"
	}
	domain, err := fetch.WebDomain(u.String())
	if err != nil || domain != q.domain {
		return nil, "outside_domain"
	}
	if strings.Contains(u.Path, "\\") || strings.Contains(u.Path, ";") {
		return nil, "ambiguous_path"
	}
	parts := strings.Split(strings.Trim(u.Path, "/"), "/")
	counts := map[string]int{}
	for _, part := range parts {
		if part == "." || part == ".." {
			return nil, "ambiguous_path"
		}
		counts[strings.ToLower(part)]++
		if part != "" && counts[strings.ToLower(part)] >= 3 {
			return nil, "repeated_path"
		}
		switch strings.ToLower(part) {
		case "logout", "log-out", "signout", "sign-out", "checkout", "add-to-cart":
			return nil, "action_route"
		}
	}
	if len(parts) > 12 {
		return nil, "path_depth"
	}
	query, err := url.ParseQuery(u.RawQuery)
	if err != nil {
		return nil, "invalid_query"
	}
	for key := range query {
		lower := strings.ToLower(key)
		if lower == "action" || lower == "add-to-cart" {
			return nil, "action_route"
		}
		if strings.HasPrefix(lower, "utm_") || lower == "gclid" || lower == "fbclid" {
			delete(query, key)
			continue
		}
		if len(key) > 64 || len(query[key]) != 1 || len(query[key][0]) > 128 {
			return nil, "query_complexity"
		}
	}
	if len(query) > 4 {
		return nil, "query_complexity"
	}
	u.RawQuery = query.Encode()
	u.ForceQuery = false
	return u, ""
}

var webNumbers = regexp.MustCompile(`[0-9]+`)

func webShape(u *url.URL) string {
	keys := make([]string, 0, len(u.Query()))
	for key := range u.Query() {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	// Bound numeric calendar/pagination paths and faceted combinations without
	// deleting meaningful query values from the retained URL.
	return Origin(u.String()) + webNumbers.ReplaceAllString(u.EscapedPath(), "#") + "?" + strings.Join(keys, "&")
}

func webPriority(u *url.URL) int {
	for _, group := range []struct {
		words []string
		rank  int
	}{{[]string{"contact", "services", "locations", "pricing", "prices"}, 0}, {[]string{"about", "team", "case-studies", "service-areas"}, 1}} {
		for _, part := range strings.Split(strings.ToLower(u.Path), "/") {
			for _, word := range group.words {
				if part == word {
					return group.rank
				}
			}
		}
	}
	return 2
}

// Observe records redirect targets as seen too. The caller retains the capture;
// this prevents a later navigation link from spending another page on a target.
func (q *WebQueue) Observe(raw string) error {
	u, reason := q.normalize(raw)
	if reason != "" {
		return fmt.Errorf("captured page outside navigation scope: %s", reason)
	}
	key := u.String()
	if !q.seen[key] {
		if len(q.seen) >= webCapacity {
			return errors.New("web frontier capacity")
		}
		q.seen[key] = true
		q.shapes[webShape(u)]++
	}
	kept := q.pending[:0]
	for _, e := range q.pending {
		if e.URL != key {
			kept = append(kept, e)
		}
	}
	q.pending = kept
	return nil
}

// Expand extracts anchors only: no scripts, forms, assets or network work.
// It bounds token size, token count and link count independently of body size.
// HTML directives such as nofollow do not grant/revoke acquisition permission.
func (q *WebQueue) Expand(parent WebEntry, capturedURL, artifact string, body []byte) ([]WebDecision, error) {
	decisions := []WebDecision{}
	if len(body) > 2<<20 || !utf8.Valid(body) {
		return decisions, errors.New("navigation requires bounded UTF-8 HTML")
	}
	base, reason := q.normalize(capturedURL)
	if reason != "" || artifact == "" {
		return decisions, errors.New("invalid navigation capture provenance")
	}
	if parent.Depth >= 3 {
		return decisions, errors.New("web navigation depth reached")
	}
	tokenizer := html.NewTokenizer(bytes.NewReader(body))
	tokenizer.SetMaxBuf(64 << 10)
	hrefs := []string{}
	baseSeen := false
	baseInvalid := false
	ignored := 0
	for tokens := 0; ; tokens++ {
		if tokens >= 50000 {
			return decisions, errors.New("navigation token count reached")
		}
		kind := tokenizer.Next()
		if kind == html.ErrorToken {
			if tokenizer.Err() != io.EOF {
				return decisions, fmt.Errorf("navigation tokenizer: %w", tokenizer.Err())
			}
			break
		}
		if kind != html.StartTagToken && kind != html.EndTagToken && kind != html.SelfClosingTagToken {
			continue
		}
		t := tokenizer.Token()
		if t.Data == "template" || t.Data == "noscript" {
			if kind == html.StartTagToken {
				ignored++
			} else if kind == html.EndTagToken && ignored > 0 {
				ignored--
			}
			continue
		}
		if ignored > 0 || kind == html.EndTagToken {
			continue
		}
		if t.Data != "a" && t.Data != "base" {
			continue
		}
		href := ""
		hasHref, download := false, false
		for _, attr := range t.Attr {
			if attr.Key == "href" && !hasHref {
				href, hasHref = strings.TrimSpace(attr.Val), true
			}
			if attr.Key == "download" {
				download = true
			}
		}
		if !hasHref {
			continue
		}
		if t.Data == "base" {
			if !baseSeen {
				baseSeen = true
				u, err := url.Parse(href)
				if err != nil {
					baseInvalid = true
				} else if candidate, why := q.normalize(base.ResolveReference(u).String()); why != "" {
					baseInvalid = true
				} else {
					base = candidate
				}
			}
			continue
		}
		if download {
			continue
		}
		if len(hrefs) >= webLinksPerPage {
			return decisions, errors.New("navigation link count reached")
		}
		if len(href) > 4096 {
			return decisions, errors.New("navigation href length reached")
		}
		hrefs = append(hrefs, href)
	}
	for _, href := range hrefs {
		d := WebDecision{Href: href}
		u, err := url.Parse(href)
		if err != nil || href == "" || strings.HasPrefix(href, "#") {
			d.Reason = "empty_fragment_or_invalid"
		} else if baseInvalid && !u.IsAbs() {
			d.Reason = "unapproved_base"
		} else {
			u = base.ResolveReference(u)
			u.Fragment, u.RawFragment = "", ""
			normalized, why := q.normalize(u.String())
			if why != "" {
				d.Reason = why
			} else {
				u = normalized
				d.URL = u.String()
				ext := strings.ToLower(path.Ext(u.Path))
				switch {
				case ext != "" && ext != ".html" && ext != ".htm" && ext != ".php" && ext != ".aspx":
					d.Reason = "non_html_extension"
				case q.seen[d.URL]:
					d.Reason = "duplicate_url"
				case q.shapes[webShape(u)] >= 3:
					d.Reason = "repeated_path_query_shape"
				case len(q.seen) >= webCapacity:
					d.Reason = "frontier_capacity"
				default:
					d.Reason = "queued"
					q.seen[d.URL] = true
					q.shapes[webShape(u)]++
					q.pending = append(q.pending, WebEntry{URL: d.URL, Parent: capturedURL, Artifact: artifact, Depth: parent.Depth + 1, Priority: webPriority(u)})
				}
			}
		}
		decisions = append(decisions, d)
	}
	sortWebEntries(q.pending)
	return decisions, nil
}
