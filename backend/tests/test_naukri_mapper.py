"""Unit tests for Naukri → NormalizedJob mapping (no network)."""

from datetime import datetime, timezone

from app.sources.base import FetchParams
from app.sources.naukri import build_naukri_actor_input, map_naukri_item


def _valid_item(**overrides):
    base = {
        "id": "120526025748",
        "title": "Software Developer",
        "url": "https://www.naukri.com/job-listings-software-developer-120526025748",
        "company": {
            "id": 1318400,
            "name": "TECS Pvt Ltd",
            "websiteUrl": "https://www.tecs.example",
        },
        "salary": {
            "currency": "INR",
            "minimum": 125000,
            "maximum": 500000,
            "label": "1.25-5 Lacs",
        },
        "experience": {"text": "0-3 Yrs", "minimum": "0", "maximum": "3"},
        "description": {
            "full": "<p>Build .NET apps</p>",
            "short": "Graduate with strong .NET knowledge",
        },
        "createdDate": 1778580178088,
        "employmentType": "Full Time, Permanent",
        "jobType": "fulltime",
        "wfhType": "0",
        "skills": {"preferred": ["C#", ".Net"], "other": ["SQL"]},
        "locations": [
            {"label": "Goregaon"},
            {"label": "Mumbai (All Areas)"},
        ],
        "ambitionBox": {"companyInfo": {"AggregateRating": "3.9"}},
    }
    base.update(overrides)
    return base


def test_valid_naukri_job_maps_to_normalized() -> None:
    job = map_naukri_item(_valid_item())
    assert job is not None
    assert job.source == "naukri"
    assert job.source_job_id == "120526025748"
    assert job.title == "Software Developer"
    assert job.company == "TECS Pvt Ltd"
    assert job.company_url == "https://www.tecs.example"
    assert job.job_url.endswith("120526025748")
    assert job.description == "Graduate with strong .NET knowledge"
    assert job.location == "Goregaon, Mumbai (All Areas)"
    assert job.employment_type == "Full Time, Permanent"
    assert job.work_arrangement == "office"
    assert job.salary["currency"] == "INR"
    assert job.experience["text"] == "0-3 Yrs"
    assert job.skills == ["C#", ".Net", "SQL"]
    assert job.posted_at == datetime.fromtimestamp(1778580178.088, tz=timezone.utc)
    assert job.raw_data["ambitionBox"]["companyInfo"]["AggregateRating"] == "3.9"


def test_missing_optional_fields_become_none() -> None:
    job = map_naukri_item({"id": "1", "title": "Engineer"})
    assert job is not None
    assert job.company is None
    assert job.company_url is None
    assert job.job_url is None
    assert job.description is None
    assert job.location is None
    assert job.salary is None
    assert job.experience is None
    assert job.skills is None
    assert job.posted_at is None
    assert job.work_arrangement is None


def test_malformed_job_returns_none() -> None:
    assert map_naukri_item("x") is None
    assert map_naukri_item({"title": "no id"}) is None
    assert map_naukri_item({"id": "1"}) is None


def test_multiple_jobs_mapping() -> None:
    items = [
        _valid_item(id="1", title="A"),
        {"title": "broken"},
        _valid_item(id="2", title="B"),
    ]
    jobs = [j for j in (map_naukri_item(i) for i in items) if j is not None]
    assert [j.source_job_id for j in jobs] == ["1", "2"]


def test_build_actor_input_from_fetch_params() -> None:
    params = FetchParams(
        query="python",
        location="Bengaluru",
        limit=40,
        extra={"jobAge": "7", "wfhType": ["2", "3"], "sort": "f"},
    )
    actor_input = build_naukri_actor_input(params)
    assert actor_input == {
        "keywords": "python",
        "location": "Bengaluru",
        "limit": 40,
        "jobAge": "7",
        "wfhType": ["2", "3"],
        "sort": "f",
    }


def test_created_date_text_fallback() -> None:
    job = map_naukri_item(
        {
            "id": "9",
            "title": "Dev",
            "createdDateText": "2026-05-12 15:32:58",
        }
    )
    assert job is not None
    assert job.posted_at == datetime(2026, 5, 12, 15, 32, 58, tzinfo=timezone.utc)


def test_remote_wfh_type() -> None:
    job = map_naukri_item(_valid_item(wfhType="2"))
    assert job is not None
    assert job.work_arrangement == "remote"
