"""Wellfound (AngelList) Jobs source via Apify actor memo23/wellfound-jobs-scraper."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.config import Settings, get_settings
from app.domain.normalized_job import NormalizedJob
from app.integrations.apify.client import ApifyClient, ApifyError
from app.sources.base import FetchParams, JobSource

logger = logging.getLogger(__name__)

_WELLFOUND_ACTOR_INPUT_KEYS = frozenset(
    {
        "startUrls",
        "keyword",
        "location",
        "maxItems",
        "maxConcurrency",
        "maxRequestRetries",
        "proxy",
        "remoteOnly",
        "jobTitle",
        "jobType",
        "experience",
        "minSalary",
        "maxSalary",
        "includeNoSalary",
        "companyCategories",
        "includeCompanies",
        "excludeCompanies",
        "maxAgeMinutes",
        "sort",
        "enrichCompanyProfile",
        "enrichJobDetail",
        "incrementalMode",
    }
)

_REMOTE_KIND_MAP = {
    "REMOTE": "remote",
    "ONSITE": "onsite",
    "HYBRID": "hybrid",
}


class WellfoundJobSource(JobSource):
    key = "wellfound"
    display_name = "Wellfound Jobs (Apify)"

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        apify_client: ApifyClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._apify_client = apify_client

    async def fetch(self, params: FetchParams | None = None) -> list[NormalizedJob]:
        params = params or FetchParams()
        client = self._apify_client or self._build_client()
        owns_client = self._apify_client is None

        try:
            run_input = build_wellfound_actor_input(params)
            items = await client.run_actor_and_get_items(
                self._settings.apify_wellfound_actor_id,
                run_input,
            )
        finally:
            if owns_client:
                await client.aclose()

        if not items:
            logger.info("Wellfound Apify run returned empty dataset")
            return []

        jobs: list[NormalizedJob] = []
        for item in items:
            mapped = map_wellfound_item(item)
            if mapped is None:
                continue
            jobs.append(mapped)

        logger.info(
            "Wellfound source normalized %s/%s dataset items",
            len(jobs),
            len(items),
        )
        return jobs

    def _build_client(self) -> ApifyClient:
        token = self._settings.apify_api_token
        if not token:
            raise ApifyError(
                "APIFY_API_TOKEN is not configured; cannot run Wellfound scraper"
            )
        return ApifyClient(
            token=token,
            base_url=self._settings.apify_base_url,
            timeout_seconds=self._settings.apify_timeout_seconds,
            poll_interval_seconds=self._settings.apify_poll_interval_seconds,
        )


def build_wellfound_actor_input(params: FetchParams) -> dict[str, Any]:
    """Map generic FetchParams (+ extras) onto the Wellfound actor input schema."""
    actor_input: dict[str, Any] = {}

    extras: dict[str, Any] = {}
    if params.extra:
        extras.update(params.extra)
    model_extra = getattr(params, "__pydantic_extra__", None) or {}
    if model_extra:
        extras.update(model_extra)

    for key in _WELLFOUND_ACTOR_INPUT_KEYS:
        if key in extras and extras[key] is not None:
            actor_input[key] = extras[key]

    if params.query and "keyword" not in actor_input:
        actor_input["keyword"] = params.query
    if params.location and "location" not in actor_input:
        actor_input["location"] = params.location
    if params.limit is not None and "maxItems" not in actor_input:
        actor_input["maxItems"] = params.limit

    return actor_input


def map_wellfound_item(item: Any) -> NormalizedJob | None:
    """
    Map one Wellfound dataset item to NormalizedJob.

    Returns None for malformed / incomplete items (missing id or title).
    Never fabricates missing optional fields.
    """
    if not isinstance(item, dict):
        logger.warning("Skipping malformed Wellfound item (not an object)")
        return None

    source_job_id = _as_optional_str(item.get("jobId") or item.get("id"))
    title = _as_optional_str(item.get("jobTitle") or item.get("title"))
    if source_job_id is None or title is None:
        logger.warning(
            "Skipping Wellfound item missing required jobId/jobTitle: keys=%s",
            list(item.keys())[:20],
        )
        return None

    company = _as_optional_str(item.get("companyName"))
    company_url = _as_optional_str(
        item.get("companyWebsiteUrl") or item.get("companyUrl")
    )
    job_url = _as_optional_str(item.get("jobUrl") or item.get("url"))
    description = _extract_description(item)
    location = _extract_location(item.get("locations"))
    employment_type = _as_optional_str(item.get("jobType"))
    work_arrangement = _map_work_arrangement(item)
    salary = _map_salary(item)
    experience = _map_experience(item)
    posted_at = _parse_posted_at(item.get("postedAt") or item.get("postedAtUnix"))

    try:
        return NormalizedJob(
            source="wellfound",
            source_job_id=source_job_id,
            title=title,
            company=company,
            company_url=company_url,
            job_url=job_url,
            description=description,
            location=location,
            employment_type=employment_type,
            work_arrangement=work_arrangement,
            salary=salary,
            experience=experience,
            skills=None,
            posted_at=posted_at,
            raw_data=dict(item),
            requirements=[],
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to normalize Wellfound item id=%s", source_job_id)
        return None


def _extract_description(item: dict[str, Any]) -> str | None:
    for key in ("jobDescription", "description", "jobDescriptionSnippet"):
        text = _as_optional_str(item.get(key))
        if text is not None:
            return text
    return None


def _extract_location(locations: Any) -> str | None:
    if locations is None:
        return None
    if isinstance(locations, str):
        return _as_optional_str(locations)
    if isinstance(locations, list):
        labels: list[str] = []
        for entry in locations:
            if isinstance(entry, str):
                text = _as_optional_str(entry)
                if text:
                    labels.append(text)
            elif isinstance(entry, dict):
                text = _as_optional_str(
                    entry.get("name")
                    or entry.get("label")
                    or entry.get("displayName")
                    or entry.get("city")
                )
                if text:
                    labels.append(text)
        if not labels:
            return None
        return ", ".join(labels)
    return None


def _map_work_arrangement(item: dict[str, Any]) -> str | None:
    remote_kind = _as_optional_str(item.get("remoteKind"))
    if remote_kind is not None:
        mapped = _REMOTE_KIND_MAP.get(remote_kind.upper())
        if mapped is not None:
            return mapped
        return remote_kind.lower()

    remote = item.get("remote")
    if isinstance(remote, bool):
        return "remote" if remote else None
    return None


def _map_salary(item: dict[str, Any]) -> dict[str, Any] | None:
    salary: dict[str, Any] = {}

    compensation = item.get("compensation")
    if isinstance(compensation, dict) and compensation:
        return compensation
    if isinstance(compensation, str) and compensation.strip():
        salary["raw"] = compensation.strip()

    for src, dest in (
        ("compensationMin", "min"),
        ("compensationMax", "max"),
        ("compensationCurrency", "currency"),
    ):
        value = item.get(src)
        if value is not None and value != "":
            salary[dest] = value

    if "hasEquity" in item and item.get("hasEquity") is not None:
        salary["hasEquity"] = item.get("hasEquity")
    equity = _as_optional_str(item.get("equity"))
    if equity is not None:
        salary["equity"] = equity

    return salary or None


def _map_experience(item: dict[str, Any]) -> dict[str, Any] | None:
    exp: dict[str, Any] = {}
    years_min = item.get("yearsExperienceMin")
    years_max = item.get("yearsExperienceMax")
    if years_min is not None and years_min != "":
        exp["years_min"] = years_min
    if years_max is not None and years_max != "":
        exp["years_max"] = years_max
    return exp or None


def _as_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_posted_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.isdigit():
            return _parse_posted_at(int(text))
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt
    return None
