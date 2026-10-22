package frontier

import (
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/phuyalgaurav/bizdar/internal/fetch"
)

func navigationApproval() fetch.WebApproval {
	return fetch.WebApproval{Rule: "synthetic-navigation", EvidenceURL: "https://example.com/terms", Origins: []string{"https://example.com", "https://www.example.com"}, ValidUntil: time.Now().Add(time.Hour)}
}

func navigationQueue(t *testing.T) (*WebQueue, WebEntry) {
	t.Helper()
	q, err := NewWeb("https://example.com/", navigationApproval())
	if err != nil {
		t.Fatal(err)
	}
	seed, _ := q.Pop()
	return q, seed
}

func TestWebNavigationPreservesProvenancePrioritizesAndDeduplicates(t *testing.T) {
	q, seed := navigationQueue(t)
	body := `<a href="/news">News</a><a href="/services?version=2&amp;lang=en#prices" rel="nofollow">Services</a>
<a href="/contact?utm_source=search#form">Contact</a><a href="/contact">Duplicate</a>
<a href="https://www.example.com/locations">Locations</a><a href="/about">About</a>`
	d, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic-parent", []byte(body))
	if err != nil || len(d) != 6 || d[3].Reason != "duplicate_url" {
		t.Fatalf("navigation: %+v %v", d, err)
	}
	want := []string{"https://example.com/contact", "https://example.com/services?lang=en&version=2", "https://www.example.com/locations", "https://example.com/about", "https://example.com/news"}
	for _, raw := range want {
		e, ok := q.Pop()
		if !ok || e.URL != raw || e.Parent != seed.URL || e.Artifact != "urn:sha256:synthetic-parent" || e.Depth != 1 {
			t.Fatalf("lost order/provenance: %+v want %s", e, raw)
		}
	}
}

func TestWebNavigationNeverTurnsContentIntoOriginApprovalOrActions(t *testing.T) {
	q, seed := navigationQueue(t)
	body := `<script>const x='<a href="/script">';</script><template><a href="/template"></a></template>
<form action="/submit"><input name="href" value="/form"></form><a href="/brochure.pdf">PDF</a>
<a href="/logout">Logout</a><a href="/?action=delete">Delete</a><a href="/file.html" download>File</a>
<a href="http://169.254.169.254/latest">Private</a><a href="https://unapproved.example.com/">Unapproved</a>
<a href="javascript:alert(1)">Script</a><a href="mailto:hello@example.com">Email</a><a href="#contact">Fragment</a>
<a href="/%2e%2e/private">Dot</a><a href="/a/a/a">Loop</a><a href="/contact">Public</a>`
	d, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(body))
	if err != nil {
		t.Fatal(err)
	}
	if len(q.Pending()) != 1 || q.Pending()[0].URL != "https://example.com/contact" {
		t.Fatalf("unwanted navigation: %+v %+v", q.Pending(), d)
	}
	approval := navigationApproval()
	approval.Origins = append(approval.Origins, "https://unrelated.org")
	if _, err := NewWeb(seed.URL, approval); err == nil {
		t.Fatal("cross-domain approval could escape this site's crawl scope")
	}
	approval.Origins = []string{"https://one.github.io", "https://two.github.io"}
	if _, err := NewWeb("https://one.github.io/", approval); err == nil {
		t.Fatal("separate private-suffix tenants treated as one site")
	}
}

func TestWebNavigationBaseAppliesEvenToEarlierAnchors(t *testing.T) {
	for _, tc := range []struct{ base, want string }{{"/public/", "https://example.com/public/contact"}, {"https://evil.org/", ""}, {"http://127.0.0.1/", ""}, {"https://unapproved.example.com/", ""}} {
		q, seed := navigationQueue(t)
		body := `<a href="contact">Contact</a><base href="` + tc.base + `"><base href="/ignored/">`
		d, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(body))
		if err != nil || len(d) != 1 {
			t.Fatal(d, err)
		}
		if tc.want == "" {
			if d[0].Reason != "unapproved_base" || len(q.Pending()) != 0 {
				t.Fatal("unapproved base resolved against the wrong page", d)
			}
		} else if len(q.Pending()) != 1 || q.Pending()[0].URL != tc.want {
			t.Fatal("base ignored", q.Pending())
		}
	}
	q, seed := navigationQueue(t)
	d, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(`<base href="http://evil.org/"><a href="//www.example.com/contact">Contact</a>`))
	if err != nil || len(d) != 1 || d[0].Reason != "unapproved_base" || len(q.Pending()) != 0 {
		t.Fatal("protocol-relative URL borrowed the capture scheme after base rejection", d, err)
	}
}

func TestWebNavigationBoundsFacetsCalendarsQueriesAndRedirectDuplicates(t *testing.T) {
	q, seed := navigationQueue(t)
	body := ""
	for n := 1; n <= 10; n++ {
		body += fmt.Sprintf(`<a href="/calendar/2026/10/%d">Date</a><a href="/results?page=%d&amp;sector=builders">Next</a>`, n, n)
	}
	_, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(body))
	if err != nil || len(q.Pending()) != 6 {
		t.Fatalf("unbounded shape expansion: %+v %v", q.Pending(), err)
	}
	for _, e := range q.Pending() {
		if strings.Contains(e.URL, "results") && !strings.Contains(e.URL, "sector=builders") {
			t.Fatal("meaningful facet value stripped")
		}
	}
	if err := q.Observe(q.Pending()[0].URL); err != nil || len(q.Pending()) != 5 {
		t.Fatal("captured redirect target remains pending", err)
	}
	_, err = q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(`<a href="/?x=1&amp;x=2">Repeated</a><a href="/?a=1&amp;b=2&amp;c=3&amp;d=4&amp;e=5">Many</a>`))
	if err != nil || len(q.Pending()) != 5 {
		t.Fatal("query complexity expanded", err)
	}
}

func TestWebNavigationParserFailuresDoNotPartiallyExpandAndDepthIsBounded(t *testing.T) {
	for _, body := range [][]byte{
		[]byte(`<a href="/contact">` + strings.Repeat("x", 2<<20)),
		[]byte(`<a href="/contact">` + strings.Repeat("x", 65<<10)),
		[]byte(strings.Repeat(`<a href="/contact">x</a>`, 513)),
		[]byte(strings.Repeat(`<i></i>`, 25001)),
		{0xff},
	} {
		q, seed := navigationQueue(t)
		if _, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", body); err == nil || len(q.Pending()) != 0 {
			t.Fatal("invalid/oversized page partially expanded", err)
		}
	}
	q, seed := navigationQueue(t)
	seed.Depth = 3
	if _, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(`<a href="/contact">`)); err == nil {
		t.Fatal("depth overflow")
	}
}

func TestWebNavigationTotalIndexCapacityDoesNotGrowWithNewPaths(t *testing.T) {
	q, seed := navigationQueue(t)
	body := ""
	for n := 0; n < 400; n++ {
		// Alphabetic segments avoid relying on the per-shape trap limit.
		suffix := string(rune('a'+n/26)) + string(rune('a'+n%26))
		body += `<a href="/page-` + suffix + `">Link</a>`
	}
	d, err := q.Expand(seed, seed.URL, "urn:sha256:synthetic", []byte(body))
	if err != nil || len(q.seen) != 256 || len(q.Pending()) != 255 || d[len(d)-1].Reason != "frontier_capacity" {
		t.Fatal("index overflow", len(q.seen), len(q.Pending()), err)
	}
}
