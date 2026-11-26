"""Indeed Jobs source via Apify actor curious_coder/indeed-scraper."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

from app.config import Settings, get_settings
from app.domain.normalized_job import NormalizedJob
from app.integrations.apify.client import ApifyClient, ApifyError
from app.sources.base import FetchParams, JobSource

logger = logging.getLogger(__name__)

_INDEED_ACTOR_INPUT_KEYS = frozenset(
    {
        "country",
        "query",
        "location",
        "radiusKm",
        "postedWithinDays",
        "count",
    }
)

# Indeed country subdomain → site origin for absolute job URLs
_COUNTRY_ORIGINS: dict[str, str] = {
    "us": "https://www.indeed.com",
    "uk": "https://uk.indeed.com",
    "ca": "https://ca.indeed.com",
    "in": "https://in.indeed.com",
    "au": "https://au.indeed.com",
    "de": "https://de.indeed.com",
    "fr": "https://fr.indeed.com",
    "nl": "https://nl.indeed.com",
    "sg": "https://sg.indeed.com",
    "jp": "https://jp.indeed.com",
    "br": "https://br.indeed.com",
    "mx": "https://mx.indeed.com",
    "ie": "https://ie.indeed.com",
    "za": "https://za.indeed.com",
    "ae": "https://ae.indeed.com",
}


class IndeedJobSource(JobSource):
    key = "indeed"
    display_name = "Indeed Jobs (Apify)"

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
            run_input = build_indeed_actor_input(params)
            items = await client.run_actor_and_get_items(
                self._settings.apify_indeed_actor_id,
                run_input,
            )
        finally:
            if owns_client:
                await client.aclose()

        if not items:
            logger.info("Indeed Apify run returned empty dataset")
            return []

        country = _as_optional_str(run_input.get("country")) or "us"
        jobs: list[NormalizedJob] = []
        for item in items:
            mapped = map_indeed_item(item, country=country)
            if mapped is None:
                continue
            jobs.append(mapped)

        logger.info(
            "Indeed source normalized %s/%s dataset items",
            len(jobs),
            len(items),
        )
        return jobs

    def _build_client(self) -> ApifyClient:
        token = self._settings.apify_api_token
        if not token:
            raise ApifyError(
                "APIFY_API_TOKEN is not configured; cannot run Indeed scraper"
            )
        return ApifyClient(
            token=token,
            base_url=self._settings.apify_base_url,
            timeout_seconds=self._settings.apify_timeout_seconds,
            poll_interval_seconds=self._settings.apify_poll_interval_seconds,
        )


def build_indeed_actor_input(params: FetchParams) -> dict[str, Any]:
    """Map generic FetchParams (+ extras) onto the Indeed actor input schema."""
    actor_input: dict[str, Any] = {}

    extras: dict[str, Any] = {}
    if params.extra:
        extras.update(params.extra)
    model_extra = getattr(params, "__pydantic_extra__", None) or {}
    if model_extra:
        extras.update(model_extra)

    for key in _INDEED_ACTOR_INPUT_KEYS:
        if key in extras and extras[key] is not None:
            actor_input[key] = extras[key]

    if params.query and "query" not in actor_input:
        actor_input["query"] = params.query
    if params.location and "location" not in actor_input:
        actor_input["location"] = params.location
    if params.limit is not None and "count" not in actor_input:
        actor_input["count"] = params.limit

    if "country" not in actor_input:
        actor_input["country"] = "us"

    return actor_input


def map_indeed_item(item: Any, *, country: str = "us") -> NormalizedJob | None:
    """
    Map one Indeed dataset item to NormalizedJob.

    Returns None for malformed / incomplete items (missing id or title).
    Never fabricates missing optional fields.
    """
    if not isinstance(item, dict):
        logger.warning("Skipping malformed Indeed item (not an object)")
        return None

    source_job_id = _extract_job_id(item)
    title = _as_optional_str(item.get("title"))
    if source_job_id is None or title is None:
        logger.warning(
            "Skipping Indeed item missing required id/title: keys=%s",
            list(item.keys())[:20],
        )
        return None

    company_details = item.get("companyDetails")
    company = None
    company_url = None
    if isinstance(company_details, dict):
        company = _as_optional_str(company_details.get("name"))
        company_url = _as_optional_str(company_details.get("websiteUrl"))

    if company is None:
        company = _as_optional_str(item.get("jobSourceName"))

    job_url = _resolve_job_url(item, country=country)
    description = _as_optional_str(item.get("jobDescription"))
    location = _extract_location(item)
    employment_type = _extract_employment_type(item.get("jobTypes"))
    salary = _map_salary(item.get("salary"))
    posted_at = _parse_posted_at(item.get("pubDate"))

    try:
        return NormalizedJob(
            source="indeed",
            source_job_id=source_job_id,
            title=title,
            company=company,
            company_url=company_url,
            job_url=job_url,
            description=description,
            location=location,
            employment_type=employment_type,
            work_arrangement=None,
            salary=salary,
            experience=None,
            skills=None,
            posted_at=posted_at,
            raw_data=dict(item),
            requirements=[],
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to normalize Indeed item id=%s", source_job_id)
        return None


def _extract_job_id(item: dict[str, Any]) -> str | None:
    for key in ("id", "jobkey", "jobKey"):
        value = _as_optional_str(item.get(key))
        if value is not None:
            return value
    return None


def _extract_location(item: dict[str, Any]) -> str | None:
    formatted = _as_optional_str(item.get("formattedLocation"))
    if formatted is not None:
        return formatted

    location = item.get("location")
    if isinstance(location, str):
        return _as_optional_str(location)
    if isinstance(location, dict):
        formatted_obj = location.get("formatted")
        if isinstance(formatted_obj, dict):
            for key in ("long", "short"):
                text = _as_optional_str(formatted_obj.get(key))
                if text is not None:
                    return text
        for key in ("fullAddress", "city"):
            text = _as_optional_str(location.get(key))
            if text is not None:
                return text

    city = _as_optional_str(item.get("jobLocationCity"))
    state = _as_optional_str(item.get("jobLocationState"))
    if city and state:
        return f"{city}, {state}"
    return city or state


def _extract_employment_type(job_types: Any) -> str | None:
    if job_types is None:
        return None
    if isinstance(job_types, str):
        return _as_optional_str(job_types)
    if isinstance(job_types, list):
        labels: list[str] = []
        for entry in job_types:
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


def _resolve_job_url(item: dict[str, Any], *, country: str) -> str | None:
    for key in ("originalApplyUrl", "url", "jobUrl"):
        absolute = _as_optional_str(item.get(key))
        if absolute and absolute.startswith(("http://", "https://")):
            return absolute

    view_link = _as_optional_str(item.get("viewJobLink"))
    if view_link is None:
        return None
    if view_link.startswith(("http://", "https://")):
        return view_link

    origin = _COUNTRY_ORIGINS.get(country.lower(), "https://www.indeed.com")
    return urljoin(origin + "/", view_link.lstrip("/"))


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
