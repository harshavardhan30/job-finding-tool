"""Unit tests for Career Site API -> NormalizedJob mapping (no network)."""

from datetime import datetime, timezone

from app.sources.base import FetchParams
from app.sources.career_site import build_career_site_actor_input, map_career_site_item


def _valid_item(**overrides):
    base = {
        "id": 2403614114,
        "title": "Software Engineer Intern",
        "organization": "Acme Corp",
        "organization_url": "https://jobs.example.com/acme",
        "url": "https://boards.greenhouse.io/acme/jobs/1",
        "date_posted": "2026-10-08T07:40:18.653",
        "locations_derived": [
            "San Francisco, California, United States",
            "Sunnyvale, California, United States",
        ],
        "employment_type": ["Full-time"],
        "ai_employment_type": ["INTERN"],
        "ai_work_arrangement": "On-site",
        "ai_experience_level": "0-2",
        "ai_salary_currency": "USD",
        "ai_salary_min_value": 107400,
        "ai_salary_max_value": 158000,
        "ai_salary_unit_text": "YEAR",
        "ai_key_skills": ["Python", "SQL"],
        "description_text": "Build things.",
        "org_linkedin_website": "https://acme.example",
    }
    base.update(overrides)
    return base


def test_valid_item_maps_to_normalized() -> None:
    item = _valid_item()
    job = map_career_site_item(item)
    assert job is not None
    assert job.source == "career_site"
    assert job.source_job_id == "2403614114"
    assert job.title == "Software Engineer Intern"
    assert job.company == "Acme Corp"
    assert job.company_url == "https://acme.example"
    assert job.job_url == "https://boards.greenhouse.io/acme/jobs/1"
    assert job.description == "Build things."
    assert job.location == (
        "San Francisco, California, United States / Sunnyvale, California, United States"
    )
    assert job.employment_type == "INTERN"
    assert job.work_arrangement == "onsite"
    assert job.salary == {
        "min": 107400,
        "max": 158000,
        "currency": "USD",
        "unit": "YEAR",
    }
    assert job.experience == {"level": "0-2", "years_min": 0, "years_max": 2}
    assert job.skills == ["Python", "SQL"]
    assert job.posted_at == datetime(2026, 10, 8, 7, 40, 18, 653000, tzinfo=timezone.utc)
    assert job.raw_data == item


def test_missing_optional_fields_become_none() -> None:
    job = map_career_site_item({"id": 1, "title": "Engineer"})
    assert job is not None
    assert job.company is None
    assert job.company_url is None
    assert job.job_url is None
    assert job.description is None
    assert job.location is None
    assert job.employment_type is None
    assert job.work_arrangement is None
    assert job.salary is None
    assert job.experience is None
    assert job.skills is None
    assert job.posted_at is None


def test_company_url_falls_back_to_ats_page() -> None:
    job = map_career_site_item(_valid_item(org_linkedin_website=None))
    assert job is not None
    assert job.company_url == "https://jobs.example.com/acme"


def test_employment_type_falls_back_to_source_value() -> None:
    job = map_career_site_item(_valid_item(ai_employment_type=None))
    assert job is not None
    assert job.employment_type == "Full-time"


def test_location_falls_back_to_locations_alt() -> None:
    job = map_career_site_item(
        _valid_item(locations_derived=None, locations_alt=["Remote, Greece"])
    )
    assert job is not None
    assert job.location == "Remote, Greece"


def test_work_arrangement_values() -> None:
    cases = {
        "Hybrid": "hybrid",
        "On-site": "onsite",
        "Remote OK": "remote",
        "Remote Solely": "remote",
        "Something New": "something new",
    }
    for raw, expected in cases.items():
        job = map_career_site_item(_valid_item(ai_work_arrangement=raw))
        assert job is not None
        assert job.work_arrangement == expected


def test_experience_open_ended_and_unknown() -> None:
    job = map_career_site_item(_valid_item(ai_experience_level="10+"))
    assert job is not None
    assert job.experience == {"level": "10+", "years_min": 10}
    job = map_career_site_item(_valid_item(ai_experience_level="senior"))
    assert job is not None
    assert job.experience == {"level": "senior"}


def test_publisher_salary_is_merged_without_overriding_ai_values() -> None:
    raw_salary = {
        "@type": "MonetaryAmount",
        "currency": "EUR",
        "value": {"minValue": 50000, "maxValue": 70000, "unitText": "YEAR"},
    }
    job = map_career_site_item(
        _valid_item(
            salary=raw_salary,
            ai_salary_currency=None,
            ai_salary_min_value=None,
            ai_salary_max_value=None,
            ai_salary_unit_text=None,
        )
    )
    assert job is not None
    assert job.salary == {
        "raw": raw_salary,
        "min": 50000,
        "max": 70000,
        "currency": "EUR",
        "unit": "YEAR",
    }
    both = map_career_site_item(_valid_item(salary=raw_salary))
    assert both is not None
    assert both.salary["min"] == 107400
    assert both.salary["raw"] == raw_salary


def test_malformed_item_returns_none() -> None:
    assert map_career_site_item("x") is None
    assert map_career_site_item({"title": "no id"}) is None
    assert map_career_site_item({"id": 1}) is None


def test_build_actor_input_from_fetch_params() -> None:
    params = FetchParams(
        query="Software Engineer",
        location="Berlin, Berlin, Germany",
        limit=40,
        extra={"timeRange": "24h", "ats": ["greenhouse"]},
    )
    assert build_career_site_actor_input(params) == {
        "includeCompanyDetails": True,
        "titleSearch": ["Software Engineer"],
        "locationSearch": ["Berlin, Berlin, Germany"],
        "limit": 40,
        "timeRange": "24h",
        "ats": ["greenhouse"],
    }


def test_small_limit_is_raised_to_actor_minimum() -> None:
    assert build_career_site_actor_input(FetchParams(limit=3))["limit"] == 10


def test_extra_overrides_generic_params() -> None:
    params = FetchParams(
        query="engineer",
        extra={"titleSearch": ["Data:*"], "includeCompanyDetails": False},
    )
    actor_input = build_career_site_actor_input(params)
    assert actor_input["titleSearch"] == ["Data:*"]
    assert actor_input["includeCompanyDetails"] is False
