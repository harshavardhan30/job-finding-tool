"""Unit tests for Indeed → NormalizedJob mapping (no network)."""

from datetime import datetime, timezone

from app.sources.base import FetchParams
from app.sources.indeed import build_indeed_actor_input, map_indeed_item


def _valid_item(**overrides):
    base = {
        "id": "4a925aff5a7e3ea6",
        "title": "IT Site Support Technician II",
        "salary": {
            "max": 32,
            "min": 28,
            "type": "HOUR",
            "currencyCode": "USD",
        },
        "companyDetails": {
            "name": "Moog, Inc",
            "websiteUrl": "https://www.moog.com",
            "rating": 3.7,
        },
        "viewJobLink": "/viewjob?jk=4a925aff5a7e3ea6",
        "companyOverviewLink": "https://www.indeed.com/cmp/Moog,-Inc",
        "pubDate": 1775192400000,
        "formattedLocation": "Murphy, NC",
        "jobTypes": ["Full-time"],
        "benefits": [{"key": "EY33Q", "label": "Health insurance"}],
        "jobDescription": "Provide technical assistance and support.",
        "jobDescriptionHTML": "<p>Provide technical assistance and support.</p>",
        "attributes": [{"key": "CF3CP", "label": "On-site"}],
    }
    base.update(overrides)
    return base


def test_valid_indeed_job_maps_to_normalized() -> None:
    job = map_indeed_item(_valid_item(), country="us")
    assert job is not None
    assert job.source == "indeed"
    assert job.source_job_id == "4a925aff5a7e3ea6"
    assert job.title == "IT Site Support Technician II"
    assert job.company == "Moog, Inc"
    assert job.company_url == "https://www.moog.com"
    assert job.job_url == "https://www.indeed.com/viewjob?jk=4a925aff5a7e3ea6"
    assert job.description == "Provide technical assistance and support."
    assert job.location == "Murphy, NC"
    assert job.employment_type == "Full-time"
    assert job.work_arrangement is None
    assert job.salary == {
        "max": 32,
        "min": 28,
        "type": "HOUR",
        "currencyCode": "USD",
    }
    assert job.experience is None
    assert job.posted_at == datetime.fromtimestamp(1775192400, tz=timezone.utc)
    assert job.raw_data is not None
    assert job.raw_data["benefits"][0]["label"] == "Health insurance"
    assert job.raw_data["companyOverviewLink"].startswith("https://www.indeed.com")


def test_missing_optional_fields_become_none() -> None:
    job = map_indeed_item({"id": "abc", "title": "Engineer"})
    assert job is not None
    assert job.company is None
    assert job.company_url is None
    assert job.job_url is None
    assert job.description is None
    assert job.location is None
    assert job.employment_type is None
    assert job.salary is None
    assert job.posted_at is None
    assert job.raw_data == {"id": "abc", "title": "Engineer"}


def test_malformed_job_returns_none() -> None:
    assert map_indeed_item("not-a-dict") is None
    assert map_indeed_item({"title": "No id"}) is None
    assert map_indeed_item({"id": "1"}) is None
    assert map_indeed_item({"id": "", "title": "x"}) is None


def test_multiple_jobs_mapping() -> None:
    items = [
        _valid_item(id="1", title="A"),
        {"title": "broken"},
        _valid_item(id="2", title="B"),
    ]
    jobs = [j for j in (map_indeed_item(i) for i in items) if j is not None]
    assert [j.source_job_id for j in jobs] == ["1", "2"]


def test_build_actor_input_from_fetch_params() -> None:
    params = FetchParams(
        query="python",
        location="Austin, TX",
        limit=25,
        extra={"postedWithinDays": "7", "radiusKm": 50},
    )
    actor_input = build_indeed_actor_input(params)
    assert actor_input == {
        "country": "us",
        "query": "python",
        "location": "Austin, TX",
        "count": 25,
        "postedWithinDays": "7",
        "radiusKm": 50,
    }


def test_location_from_structured_object() -> None:
    job = map_indeed_item(
        {
            "id": "x1",
            "title": "Engineer",
            "location": {"formatted": {"long": "Austin, TX 78701"}},
        }
    )
    assert job is not None
    assert job.location == "Austin, TX 78701"


def test_jobkey_alias_accepted() -> None:
    job = map_indeed_item({"jobKey": "jk123", "title": "Dev"})
    assert job is not None
    assert job.source_job_id == "jk123"
