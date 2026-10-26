"""Publisher profiles are third party; lookalikes and hosted company sites are not."""

import pytest

from bizdar.discovery.identity import discovery_site
from bizdar.discovery.profiles import profile_host

PROFILES = [
    "https://www.phonepages.ca/ON/Toronto/Synthetic-Plumbing-b12345",
    "https://www.canadapages.com/synthetic-plumbing-toronto-on-5192172389/",
    "https://canadaregistry.ca/listing/synthetic-plumbing.html",
    "https://www.nexdu.com/ca/toronto-on/business/synthetic-plumbing-12345",
    "https://www.411reverselookup.ca/519-217-2389/",
    "https://www.411reverselookup.ca/People/519-217-2389/",
    "https://www.kijiji.ca/v-farming-equipment/toronto/used-equipment/12345",
    "https://ogwa.ca/wp-content/uploads/2026/01/OGWA-Directory-2026.pdf",
]


@pytest.mark.parametrize("url", PROFILES)
def test_scoped_publisher_pages_are_never_company_site_candidates(url):
    assert profile_host(url) is not None
    assert not discovery_site(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://phonepages.ca/",
        "https://phonepages.ca/company-home/",
        "https://company.phonepages.ca/ON/Toronto/Synthetic-b123",
        "https://phonepages.ca.evil.example/ON/Toronto/Synthetic-b123",
        "https://user:secret@phonepages.ca/ON/Toronto/Synthetic-b123",
        "https://phonepages.ca:8443/ON/Toronto/Synthetic-b123",
        "https://phonepages.ca/ON/Toronto/Synthetic-b123?redirect=https://example.com",
        "https://phonepages.ca/ON/Toronto/Synthetic-b123#website",
        "ftp://phonepages.ca/ON/Toronto/Synthetic-b123",
        "https://canadapages.com/synthetic-company-website/",
        "https://nexdu.com/ca/company-home/",
        "https://kijiji.ca/company-home/",
        "https://ogwa.ca/contractor/synthetic/",
        "https://ogwa.ca/wp-content/uploads/2026/01/company-brochure.pdf",
        "https://ogwa.ca.example.com/wp-content/uploads/2026/01/OGWA-Directory-2026.pdf",
        "https://[invalid",
    ],
)
def test_unknown_or_unreviewed_paths_keep_their_unknown_classification(url):
    assert profile_host(url) is None


def test_regional_index_needs_both_publisher_path_and_explicit_directory_title():
    url = "https://industrial-equipment.ontario.westoba.ca/equipment.aspx"
    assert profile_host(url) is None
    assert discovery_site(url)
    assert profile_host(url, title="Equipment (Company Directory)") == "westoba.ca"
    assert not discovery_site(url, title="Equipment (Company Directory)")
    assert (
        profile_host("https://mybusiness.westoba.ca/equipment.aspx", title="Company Directory")
        is None
    )
    assert (
        profile_host(url.replace("equipment.aspx", "home.html"), title="Company Directory") is None
    )
