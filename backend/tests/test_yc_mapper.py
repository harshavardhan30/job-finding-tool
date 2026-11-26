"""Unit tests for YC -> NormalizedJob mapping (no network)."""

from datetime import datetime, timezone

from app.sources.base import FetchParams
from app.sources.yc import build_yc_actor_input, map_yc_item


def _valid_item(**overrides):
    base = {
        "jobId": "QWdOU88-full-stack-developer-bountiful",
        "title": "Full Stack Developer - Bountiful ",
        "url": "https://www.ycombinator.com/companies/bountiful/jobs/QWdOU88-full-stack-developer-bountiful",
        "companyName": "Bountiful",
        "companySlug": "bountiful",
        "companyUrl": "https://www.ycombinator.com/companies/bountiful",
        "companyWebsite": "https://bountiful.ag/",
        "ycBatch": "W17",
        "jobType": "Full-time",
        "roleCategory": "Engineering",
        "salaryRange": "$185K - $210K",
        "salaryMin": 185000,
        "salaryMax": 210000,
        "salaryCurrency": "USD",
        "equity": "1.00%",
        "location": "San Francisco, CA, US",
        "experience": "6+ years",
        "description": "About Bountiful\nLead all software development.",
        "descriptionHtml": "<p>About Bountiful</p>",
        "datePosted": "2022-06-01T03:31:12Z",
        "founders": [{"name": "Megan Nunes", "role": "CEO"}],
    }
    base.update(overrides)
    return base


def test_valid_yc_job_maps_to_normalized() -> None:
    item = _valid_item()
    job = map_yc_item(item)
    assert job is not None
    assert job.source == "yc"
    assert job.source_job_id == "QWdOU88-full-stack-developer-bountiful"
    assert job.title == "Full Stack Developer - Bountiful"
    assert job.company == "Bountiful"
    assert job.company_url == "https://bountiful.ag/"
    assert job.job_url.endswith("QWdOU88-full-stack-developer-bountiful")
    assert job.description.startswith("About Bountiful")
    assert job.location == "San Francisco, CA, US"
    assert job.employment_type == "Full-time"
    assert job.work_arrangement is None
    assert job.salary == {
        "raw": "$185K - $210K",
        "min": 185000,
        "max": 210000,
        "currency": "USD",
        "equity": "1.00%",
    }
    assert job.experience == {"raw": "6+ years", "years_min": 6}
    assert job.posted_at == datetime(2022, 6, 1, 3, 31, 12, tzinfo=timezone.utc)
    assert job.skills is None
    assert job.raw_data == item


def test_missing_optional_fields_become_none() -> None:
    job = map_yc_item({"jobId": "1", "title": "Engineer"})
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


def test_empty_strings_are_not_stored() -> None:
    job = map_yc_item(
        _valid_item(equity="", experience="", salaryRange="", visaSponsorship="")
    )
    assert job is not None
    assert "equity" not in job.salary
    assert "raw" not in job.salary
    assert job.experience is None


def test_company_url_falls_back_to_yc_profile() -> None:
    job = map_yc_item(_valid_item(companyWebsite=None))
    assert job is not None
    assert job.company_url == "https://www.ycombinator.com/companies/bountiful"


def test_remote_only_location_is_remote() -> None:
    job = map_yc_item(_valid_item(location="Remote (US) / Remote"))
    assert job is not None
    assert job.work_arrangement == "remote"


def test_mixed_location_not_labelled_remote() -> None:
    job = map_yc_item(_valid_item(location="New York, NY, US / Remote (US)"))
    assert job is not None
    assert job.work_arrangement is None


def test_unparseable_experience_keeps_raw_only() -> None:
    job = map_yc_item(_valid_item(experience="Any"))
    assert job is not None
    assert job.experience == {"raw": "Any"}


def test_malformed_job_returns_none() -> None:
    assert map_yc_item("x") is None
    assert map_yc_item({"title": "no id"}) is None
    assert map_yc_item({"jobId": "1"}) is None


def test_multiple_jobs_mapping() -> None:
    items = [
        _valid_item(jobId="1", title="A"),
        {"title": "broken"},
        _valid_item(jobId="2", title="B"),
    ]
    jobs = [j for j in (map_yc_item(i) for i in items) if j is not None]
    assert [j.source_job_id for j in jobs] == ["1", "2"]


def test_build_actor_input_from_fetch_params() -> None:
    params = FetchParams(
        query="Software Engineer",
        location="San Francisco",
        limit=40,
        extra={"monitoringMode": False},
    )
    assert build_yc_actor_input(params) == {
        "mode": "jobs",
        "role": "software-engineer",
        "location": "san-francisco",
        "maxItems": 40,
        "monitoringMode": False,
    }


def test_unsupported_query_and_location_are_not_forwarded() -> None:
    params = FetchParams(query="rust wizard", location="Narnia", limit=5)
    assert build_yc_actor_input(params) == {"mode": "jobs", "maxItems": 5}


def test_extra_overrides_generic_params() -> None:
    params = FetchParams(
        query="designer",
        extra={"role": "science", "startUrls": ["https://www.ycombinator.com/jobs"]},
    )
    actor_input = build_yc_actor_input(params)
    assert actor_input["role"] == "science"
    assert actor_input["startUrls"] == ["https://www.ycombinator.com/jobs"]
