"""Unit tests for cross-source normalization helpers (no DB)."""

import pytest

from app.domain.job_matching import (
    canonicalize_url,
    locations_compatible,
    normalize_company,
    normalize_title,
    parse_location,
)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (
            "https://www.linkedin.com/jobs/view/senior-engineer-at-acme-4012345678?refId=a&trackingId=b",
            "https://in.linkedin.com/jobs/view/4012345678/",
        ),
        (
            "https://www.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=x",
            "https://linkedin.com/jobs/view/4012345678",
        ),
        (
            "https://www.indeed.com/viewjob?jk=ABC123&from=serp&vjs=3",
            "https://uk.indeed.com/rc/clk?jk=abc123&fccid=x",
        ),
        (
            "https://www.naukri.com/job-listings-software-engineer-acme-bengaluru-2-to-5-years-010124500123?src=jobsearchDesk",
            "https://naukri.com/job-listings-sde-acme-010124500123",
        ),
        (
            "https://boards.greenhouse.io/acme/jobs/123?gh_src=abc&utm_source=li",
            "HTTPS://Boards.Greenhouse.io/acme/jobs/123/",
        ),
        (
            "https://jobs.lever.co/acme/1f2e?lever-source=LinkedIn#apply",
            "http://jobs.lever.co/acme/1f2e",
        ),
    ],
)
def test_url_variants_canonicalize_equal(a: str, b: str) -> None:
    assert canonicalize_url(a) is not None
    assert canonicalize_url(a) == canonicalize_url(b)


def test_url_identifying_params_are_kept() -> None:
    a = canonicalize_url("https://acme.com/careers?gh_jid=111")
    b = canonicalize_url("https://acme.com/careers?gh_jid=222")
    assert a != b


def test_url_path_case_is_preserved() -> None:
    # Some ATS ids are case-sensitive (e.g. YC 'QWdOU88-...').
    assert canonicalize_url("https://x.com/jobs/AbC") != canonicalize_url(
        "https://x.com/jobs/abc"
    )


@pytest.mark.parametrize("url", [None, "", "  ", "https://acme.com/", "mailto:a@b.c"])
def test_unusable_urls_have_no_key(url) -> None:
    assert canonicalize_url(url) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Acme, Inc.", "acme"),
        ("ACME Inc", "acme"),
        ("The Acme Company", "acme"),
        ("Acme Pvt. Ltd.", "acme"),
        ("H&M Group", "h and m group"),
        ("Société Générale S.A.", "societe generale"),
        ("Co", "co"),
        (None, None),
        ("  ", None),
    ],
)
def test_normalize_company(raw, expected) -> None:
    assert normalize_company(raw) == expected


@pytest.mark.parametrize(
    ("title", "company", "expected"),
    [
        ("Sr. Software Engineer (m/f/d)", None, "senior software engineer"),
        ("Senior Software Engineer - Remote", None, "senior software engineer"),
        ("Software Engineer II (Hybrid)", None, "software engineer 2"),
        ("Front-End Engineer m/w/d", None, "frontend engineer"),
        ("Full Stack Developer - Bountiful ", "Bountiful", "fullstack developer"),
        ("Backend Engineer at Acme Inc.", "Acme", "backend engineer"),
        # meaningful qualifiers are kept
        ("Software Engineer (React Native)", None, "software engineer react native"),
        ("Remote Engineer", None, "remote engineer"),
    ],
)
def test_normalize_title(title, company, expected) -> None:
    assert normalize_title(title, company) == expected


def test_title_seniority_is_not_collapsed() -> None:
    assert normalize_title("Senior Engineer") != normalize_title("Junior Engineer")
    assert normalize_title("Software Engineer") != normalize_title("Software Engineer II")


def _compat(a: str, b: str) -> bool:
    pa, pb = parse_location(a), parse_location(b)
    assert pa is not None and pb is not None
    return locations_compatible(pa, pb)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("San Francisco, CA, US", "San Francisco, California, United States"),
        ("San Francisco, CA", "San Francisco Bay Area"),
        ("San Francisco, CA (Hybrid)", "San Francisco"),
        ("New York City, San Francisco", "San Francisco, CA, US / New York, NY, US"),
        ("Bangalore", "Bengaluru, Karnataka, India"),
        ("Greater Seattle Area", "Seattle, WA"),
        ("New York City Metropolitan Area", "New York, NY, US"),
        ("Remote (US)", "Remote, United States"),
        ("India", "India"),
    ],
)
def test_same_place_variants_are_compatible(a: str, b: str) -> None:
    assert _compat(a, b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Athens, Attica, Greece", "Heraklion, Region of Crete, Greece"),
        ("Birmingham, AL", "Birmingham, England, United Kingdom"),
        ("Portland, OR", "Portland, ME"),
        ("London, England, GB", "London, ON, Canada"),
        ("New York, NY", "Albany, New York"),
        ("Remote", "San Francisco"),
        # broad vs specific is not treated as the same place
        ("India", "Mumbai, Maharashtra, India"),
        ("Remote", "Remote (US)"),
    ],
)
def test_different_places_are_not_compatible(a: str, b: str) -> None:
    assert not _compat(a, b)


@pytest.mark.parametrize("value", [None, "", "  ", "Hybrid", "On-site"])
def test_locations_without_place_info_parse_to_none(value) -> None:
    assert parse_location(value) is None
