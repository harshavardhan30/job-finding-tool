"""Unit tests for LinkedIn → NormalizedJob mapping (no network)."""

from datetime import datetime, timezone

from app.sources.base import FetchParams
from app.sources.linkedin import build_linkedin_actor_input, map_linkedin_item


def _valid_item(**overrides):
    base = {
        "id": "123456",
        "url": "https://www.linkedin.com/jobs/view/123456",
        "title": "Backend Engineer",
        "location": "Remote",
        "companyName": "Acme Corp",
        "companyUrl": "https://www.linkedin.com/company/acme",
        "recruiterName": "Pat Recruiter",
        "recruiterUrl": "https://www.linkedin.com/in/pat",
        "experienceLevel": "Mid-Senior level",
        "contractType": "Full-time",
        "salary": "$120,000 - $150,000",
        "applyType": "EASY_APPLY",
        "postedTimeAgo": "2 days ago",
        "postedDate": "2026-01-15T12:00:00.000Z",
        "applicationsCount": 42,
        "description": "Build APIs with Python.",
        "descriptionHtml": "<p>Build APIs with Python.</p>",
    }
    base.update(overrides)
    return base


def test_valid_linkedin_job_maps_to_normalized() -> None:
    job = map_linkedin_item(_valid_item())
    assert job is not None
    assert job.source == "linkedin"
    assert job.source_job_id == "123456"
    assert job.title == "Backend Engineer"
    assert job.company == "Acme Corp"
    assert job.company_url == "https://www.linkedin.com/company/acme"
    assert job.job_url == "https://www.linkedin.com/jobs/view/123456"
    assert job.description == "Build APIs with Python."
    assert job.location == "Remote"
    assert job.employment_type == "Full-time"
    assert job.work_arrangement is None
    assert job.salary == {"raw": "$120,000 - $150,000"}
    assert job.experience == {"level": "Mid-Senior level"}
    assert job.skills is None
    assert job.posted_at == datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    assert job.raw_data is not None
    assert job.raw_data["recruiterName"] == "Pat Recruiter"
    assert job.raw_data["descriptionHtml"] == "<p>Build APIs with Python.</p>"


def test_missing_optional_fields_become_none() -> None:
    job = map_linkedin_item(
        {
            "id": "99",
            "title": "Engineer",
        }
    )
    assert job is not None
    assert job.company is None
    assert job.company_url is None
    assert job.job_url is None
    assert job.description is None
    assert job.location is None
    assert job.employment_type is None
    assert job.salary is None
    assert job.experience is None
    assert job.posted_at is None
    assert job.raw_data == {"id": "99", "title": "Engineer"}


def test_malformed_job_returns_none() -> None:
    assert map_linkedin_item("not-a-dict") is None
    assert map_linkedin_item({"title": "No id"}) is None
    assert map_linkedin_item({"id": "1"}) is None
    assert map_linkedin_item({"id": "", "title": "x"}) is None


def test_multiple_jobs_mapping() -> None:
    items = [
        _valid_item(id="1", title="A"),
        {"title": "broken"},
        _valid_item(id="2", title="B"),
    ]
    jobs = [j for j in (map_linkedin_item(i) for i in items) if j is not None]
    assert [j.source_job_id for j in jobs] == ["1", "2"]


def test_build_actor_input_from_fetch_params() -> None:
    params = FetchParams(
        query="python",
        location="Bengaluru",
        limit=10,
        extra={"easyApply": True, "datePosted": "pastWeek"},
    )
    actor_input = build_linkedin_actor_input(params)
    assert actor_input == {
        "keywords": "python",
        "location": "Bengaluru",
        "limit": 10,
        "easyApply": True,
        "datePosted": "pastWeek",
    }


def test_actor_input_prefers_explicit_keywords_extra() -> None:
    params = FetchParams(
        query="ignored",
        extra={"keywords": "explicit keywords"},
    )
    actor_input = build_linkedin_actor_input(params)
    assert actor_input["keywords"] == "explicit keywords"
