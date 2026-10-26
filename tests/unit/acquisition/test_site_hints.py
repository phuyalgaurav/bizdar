"""Directory snippet links are discovery/counterevidence, never verified identity."""

import pytest

from bizdar.discovery.site_hints import website_hints

ROW = {"canonical_name": "Synthetic Plumbing Inc."}


def hit(content, **changes):
    return {
        "url": "https://www.canpages.ca/synthetic",
        "title": "Synthetic Plumbing Inc. - Business listing",
        "content": content,
        **changes,
    }


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("Website: www.syntheticplumbing.example", "https://www.syntheticplumbing.example/"),
        ("Website · syntheticplumbing.example", "https://syntheticplumbing.example/"),
        ("Website URL: syntheticplumbing.example", "https://syntheticplumbing.example/"),
        (
            "Visit https://syntheticplumbing.example/contact.",
            "https://syntheticplumbing.example/contact",
        ),
        (
            "Website: http://syntheticplumbing.example/?a=1&amp;b=2#top",
            "http://syntheticplumbing.example/?a=1&b=2",
        ),
    ],
)
def test_explicit_directory_website_links_choose_a_capture(content, expected):
    result = website_hints(ROW, [hit(content)])
    assert result == [
        {"url": expected, "source_url": hit("")["url"], "source_title": hit("")["title"]}
    ]


@pytest.mark.parametrize(
    "entry",
    [
        hit("Website URL: N/A"),
        hit("Website: info@syntheticplumbing.example"),
        hit("info@syntheticplumbing.example"),
        hit("Website: https://127.0.0.1/private"),
        hit("Website: http://169.254.169.254/"),
        hit("Website: https://user:password@syntheticplumbing.example/"),
        hit("Website: https://syntheticplumbing.example:8443/"),
        hit("Website: www.canpages.ca/another-listing"),
        hit("Website: www.syntheticplumbing.example", title="Another Business"),
        hit(
            "Website: www.syntheticplumbing.example",
            url="https://canpages.ca.evil.example/synthetic",
        ),
        hit("Website: www.syntheticplumbing.example", url="https://facebook.com/synthetic"),
        hit("Website: www.syntheticplumbing.example", url="ftp://canpages.ca/synthetic"),
        hit(
            "Website: www.syntheticplumbing.example",
            url="https://user:password@canpages.ca/synthetic",
        ),
        hit("Website: www.syntheticplumbing.example", url="https://canpages.ca:8443/synthetic"),
        hit(None),
    ],
)
def test_missing_unrelated_unsafe_and_social_links_are_not_site_hints(entry):
    assert website_hints(ROW, [entry]) == []


def test_inspects_beyond_shortlist_and_deduplicates_bounded_links():
    results = [hit("No website field here") for _ in range(20)]
    results.extend([hit("Website: www.syntheticplumbing.example")] * 2)
    assert len(website_hints(ROW, results)) == 1
    assert len(website_hints(ROW, [hit(f"Website: www.site-{n}.example") for n in range(30)])) == 10


@pytest.mark.parametrize(
    "url",
    [
        "https://www.phonepages.ca/ON/Toronto/Synthetic-Plumbing-b12345",
        "https://www.canadapages.com/synthetic-plumbing-toronto-on-5192172389/",
        "https://canadaregistry.ca/listing/synthetic-plumbing.html",
        "https://www.nexdu.com/ca/toronto-on/business/synthetic-plumbing-12345",
        "https://www.411reverselookup.ca/519-217-2389/",
        "https://www.kijiji.ca/v-farming-equipment/toronto/used-equipment/12345",
        "https://www.n49.com/biz/123/synthetic/",
    ],
)
def test_scoped_profiles_preserve_positive_company_website_links(url):
    hints = website_hints(ROW, [hit("Website: www.syntheticplumbing.example", url=url)])
    assert hints[0]["url"] == "https://www.syntheticplumbing.example/"
    assert hints[0]["source_url"] == url


def test_association_directory_snippet_with_multiple_members_preserves_website_counterevidence():
    result = hit(
        "Synthetic Plumbing 519-217-2389 · Another Member · Website: www.member.example",
        url="https://ogwa.ca/wp-content/uploads/2026/01/OGWA-Directory-2026.pdf",
        title="Ontario Ground Water Association",
    )
    assert website_hints(ROW, [result])[0]["url"] == "https://www.member.example/"
