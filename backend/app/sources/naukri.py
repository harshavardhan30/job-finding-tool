"""Naukri Jobs source via Apify actor valig/naukri-jobs-scraper."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.config import Settings, get_settings
from app.domain.normalized_job import NormalizedJob
from app.integrations.apify.client import ApifyClient, ApifyError
from app.sources.base import FetchParams, JobSource

logger = logging.getLogger(__name__)

_NAUKRI_ACTOR_INPUT_KEYS = frozenset(
    {
        "keywords",
        "location",
        "sort",
        "wfhType",
        "jobAge",
        "experience",
        "jobPostType",
        "limit",
        "urlParam",
    }
)

_WFH_TYPE_MAP = {
    "0": "office",
    "2": "remote",
    "3": "hybrid",
}


class NaukriJobSource(JobSource):
    key = "naukri"
    display_name = "Naukri Jobs (Apify)"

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
            run_input = build_naukri_actor_input(params)
            items = await client.run_actor_and_get_items(
                self._settings.apify_naukri_actor_id,
                run_input,
            )
        finally:
            if owns_client:
                await client.aclose()

        if not items:
            logger.info("Naukri Apify run returned empty dataset")
            return []

        jobs: list[NormalizedJob] = []
        for item in items:
            mapped = map_naukri_item(item)
            if mapped is None:
                continue
            jobs.append(mapped)

        logger.info(
            "Naukri source normalized %s/%s dataset items",
            len(jobs),
            len(items),
        )
        return jobs

    def _build_client(self) -> ApifyClient:
        token = self._settings.apify_api_token
        if not token:
            raise ApifyError(
                "APIFY_API_TOKEN is not configured; cannot run Naukri scraper"
            )
        return ApifyClient(
            token=token,
            base_url=self._settings.apify_base_url,
            timeout_seconds=self._settings.apify_timeout_seconds,
            poll_interval_seconds=self._settings.apify_poll_interval_seconds,
        )


def build_naukri_actor_input(params: FetchParams) -> dict[str, Any]:
    """Map generic FetchParams (+ extras) onto the Naukri actor input schema."""
    actor_input: dict[str, Any] = {}

    extras: dict[str, Any] = {}
    if params.extra:
        extras.update(params.extra)
    model_extra = getattr(params, "__pydantic_extra__", None) or {}
    if model_extra:
        extras.update(model_extra)

    for key in _NAUKRI_ACTOR_INPUT_KEYS:
        if key in extras and extras[key] is not None:
            actor_input[key] = extras[key]

    if params.query and "keywords" not in actor_input:
        actor_input["keywords"] = params.query
    if params.location and "location" not in actor_input:
        actor_input["location"] = params.location
    if params.limit is not None and "limit" not in actor_input:
        actor_input["limit"] = params.limit

    return actor_input


def map_naukri_item(item: Any) -> NormalizedJob | None:
    """
    Map one Naukri dataset item to NormalizedJob.

    Returns None for malformed / incomplete items (missing id or title).
    Never fabricates missing optional fields.
    """
    if not isinstance(item, dict):
        logger.warning("Skipping malformed Naukri item (not an object)")
        return None

    source_job_id = _as_optional_str(item.get("id"))
    title = _as_optional_str(item.get("title"))
    if source_job_id is None or title is None:
        logger.warning(
            "Skipping Naukri item missing required id/title: keys=%s",
            list(item.keys())[:20],
        )
        return None

    company_obj = item.get("company")
    company = None
    company_url = None
    if isinstance(company_obj, dict):
        company = _as_optional_str(company_obj.get("name"))
        company_url = _as_optional_str(company_obj.get("websiteUrl"))
    elif isinstance(company_obj, str):
        company = _as_optional_str(company_obj)

    description = _extract_description(item.get("description"))
    location = _extract_location(item.get("locations"))
    salary = _map_salary(item.get("salary"))
    experience = _map_experience(item.get("experience"))
    skills = _map_skills(item.get("skills"))
    employment_type = _as_optional_str(
        item.get("employmentType") or item.get("jobType")
    )
    work_arrangement = _map_wfh_type(item.get("wfhType"))
    posted_at = _parse_posted_at(item.get("createdDate"))
    if posted_at is None:
        posted_at = _parse_posted_at(item.get("createdDateText"))

    try:
        return NormalizedJob(
            source="naukri",
            source_job_id=source_job_id,
            title=title,
            company=company,
            company_url=company_url,
            job_url=_as_optional_str(item.get("url")),
            description=description,
            location=location,
            employment_type=employment_type,
            work_arrangement=work_arrangement,
            salary=salary,
            experience=experience,
            skills=skills,
            posted_at=posted_at,
            raw_data=dict(item),
            requirements=[],
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to normalize Naukri item id=%s", source_job_id)
        return None


def _extract_description(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return _as_optional_str(value)
    if isinstance(value, dict):
        # Prefer short plain-ish text; fall back to full HTML when that is all we have
        for key in ("short", "full", "text"):
            text = _as_optional_str(value.get(key))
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
                text = _as_optional_str(entry.get("label") or entry.get("name"))
                if text:
                    labels.append(text)
        if not labels:
            return None
        return ", ".join(labels)
    return None


def _map_skills(value: Any) -> list[Any] | dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, list):
        return value or None
    if isinstance(value, dict):
        preferred = value.get("preferred")
        other = value.get("other")
        combined: list[Any] = []
        if isinstance(preferred, list):
            combined.extend(preferred)
        if isinstance(other, list):
            combined.extend(other)
        if combined:
            return combined
        return value if value else None
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else None
    return None


def _map_wfh_type(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, list) and value:
        value = value[0]
    key = str(value).strip()
    return _WFH_TYPE_MAP.get(key)


def _as_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _map_salary(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return value if value else None
    if isinstance(value, (int, float)):
        return {"amount": value}
    if isinstance(value, str):
        text = value.strip()
        return {"raw": text} if text else None
    return None


def _map_experience(value: Any) -> dict[str, Any] | list[Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return value if value else None
    if isinstance(value, list):
        return value or None
    if isinstance(value, str):
        text = value.strip()
        return {"text": text} if text else None
    if isinstance(value, (int, float)):
        return {"years": value}
    return None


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
        # "2026-05-12 15:32:58"
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
                return dt
            except ValueError:
                continue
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
