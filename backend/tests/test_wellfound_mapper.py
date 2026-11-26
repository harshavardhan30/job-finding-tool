"""Unit tests for Wellfound → NormalizedJob mapping (no network)."""

from datetime import datetime, timezone

from app.sources.base import FetchParams
from app.sources.wellfound import build_wellfound_actor_input, map_wellfound_item


def _valid_item(**overrides):
    base = {
        "jobId": "4246042",
        "jobTitle": "Sales Development Representative",
        "jobUrl": "https://wellfound.com/jobs/4246042-sales-development-representative",
        "jobDescription": "Own outbound pipeline for early-stage SaaS.",
        "compensation": "$40k – $80k • No equity",
        "compensationMin": 40000,
        "compensationMax": 80000,
        "compensationCurrency": "USD",
        "hasEquity": False,
        "locations": ["San Francisco", "New York"],
        "remote": True,
        "remoteKind": "REMOTE",
        "jobType": "full_time",
        "yearsExperienceMin": 1,
        "yearsExperienceMax": 3,
        "postedAt": "2026-05-22T06:49:02.000Z",
        "companyName": "CredShields Technologies",
        "companyUrl": "https://wellfound.com/company/credshields",
        "companyWebsiteUrl": "https://credshields.example",
        "companyStage": "Seed",
    }
    base.update(overrides)
    return base


def test_valid_wellfound_job_maps_to_normalized() -> None:
    job = map_wellfound_item(_valid_item())
    assert job is not None
    assert job.source == "wellfound"
    assert job.source_job_id == "4246042"
    assert job.title == "Sales Development Representative"
    assert job.company == "CredShields Technologies"
    assert job.company_url == "https://credshields.example"
    assert job.job_url.endswith("4246042-sales-development-representative")
    assert job.description.startswith("Own outbound")
    assert job.location == "San Francisco, New York"
    assert job.employment_type == "full_time"
    assert job.work_arrangement == "remote"
    assert job.salary == {
        "raw": "$40k – $80k • No equity",
        "min": 40000,
        "max": 80000,
        "currency": "USD",
        "hasEquity": False,
    }
    assert job.experience == {"years_min": 1, "years_max": 3}
    assert job.posted_at == datetime(2026, 5, 22, 6, 49, 2, tzinfo=timezone.utc)
    assert job.raw_data["companyStage"] == "Seed"


def test_missing_optional_fields_become_none() -> None:
    job = map_wellfound_item({"jobId": "1", "jobTitle": "Engineer"})
    assert job is not None
    assert job.company is None
    assert job.company_url is None
    assert job.job_url is None
    assert job.description is None
    assert job.location is None
    assert job.salary is None
    assert job.experience is None
    assert job.posted_at is None
    assert job.work_arrangement is None


def test_malformed_job_returns_none() -> None:
    assert map_wellfound_item("x") is None
    assert map_wellfound_item({"jobTitle": "no id"}) is None
    assert map_wellfound_item({"jobId": "1"}) is None


def test_multiple_jobs_mapping() -> None:
    items = [
        _valid_item(jobId="1", jobTitle="A"),
        {"jobTitle": "broken"},
        _valid_item(jobId="2", jobTitle="B"),
    ]
    jobs = [j for j in (map_wellfound_item(i) for i in items) if j is not None]
    assert [j.source_job_id for j in jobs] == ["1", "2"]


def test_build_actor_input_from_fetch_params() -> None:
    params = FetchParams(
        query="software engineer",
        location="san-francisco",
        limit=40,
        extra={"remoteOnly": True, "sort": "newest"},
    )
    actor_input = build_wellfound_actor_input(params)
    assert actor_input == {
        "keyword": "software engineer",
        "location": "san-francisco",
        "maxItems": 40,
        "remoteOnly": True,
        "sort": "newest",
    }


def test_hybrid_remote_kind() -> None:
    job = map_wellfound_item(_valid_item(remoteKind="HYBRID", remote=False))
    assert job is not None
    assert job.work_arrangement == "hybrid"


def test_posted_at_unix_fallback() -> None:
    job = map_wellfound_item(
        {"jobId": "9", "jobTitle": "Dev", "postedAtUnix": 1779432542}
    )
    assert job is not None
    assert job.posted_at == datetime.fromtimestamp(1779432542, tz=timezone.utc)
