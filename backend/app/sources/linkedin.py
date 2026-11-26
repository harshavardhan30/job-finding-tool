"""LinkedIn Jobs source via Apify actor valig/linkedin-jobs-scraper."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.config import Settings, get_settings
from app.domain.normalized_job import NormalizedJob
from app.integrations.apify.client import ApifyClient, ApifyError
from app.sources.base import FetchParams, JobSource

logger = logging.getLogger(__name__)

# Actor input keys accepted from FetchParams.extra / top-level extras
_LINKEDIN_ACTOR_INPUT_KEYS = frozenset(
    {
        "keywords",
        "location",
        "datePosted",
        "companyName",
        "companyId",
        "easyApply",
        "under10Applicants",
        "limit",
        "urlParam",
        "skipJobId",
        "titleInclude",
        "titleExclude",
    }
)


class LinkedInJobSource(JobSource):
    key = "linkedin"
    display_name = "LinkedIn Jobs (Apify)"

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
            run_input = build_linkedin_actor_input(params)
            items = await client.run_actor_and_get_items(
                self._settings.apify_linkedin_actor_id,
                run_input,
            )
        finally:
            if owns_client:
                await client.aclose()

        if not items:
            logger.info("LinkedIn Apify run returned empty dataset")
            return []

        jobs: list[NormalizedJob] = []
        for item in items:
            mapped = map_linkedin_item(item)
            if mapped is None:
                continue
            jobs.append(mapped)

        logger.info(
            "LinkedIn source normalized %s/%s dataset items",
            len(jobs),
            len(items),
        )
        return jobs

    def _build_client(self) -> ApifyClient:
        token = self._settings.apify_api_token
        if not token:
            raise ApifyError(
                "APIFY_API_TOKEN is not configured; cannot run LinkedIn scraper"
            )
        return ApifyClient(
            token=token,
            base_url=self._settings.apify_base_url,
            timeout_seconds=self._settings.apify_timeout_seconds,
            poll_interval_seconds=self._settings.apify_poll_interval_seconds,
        )


def build_linkedin_actor_input(params: FetchParams) -> dict[str, Any]:
    """Map generic FetchParams (+ extras) onto the LinkedIn actor input schema."""
    actor_input: dict[str, Any] = {}

    # Direct extras / model_extra may carry actor-native keys
    extras: dict[str, Any] = {}
    if params.extra:
        extras.update(params.extra)
    model_extra = getattr(params, "__pydantic_extra__", None) or {}
    if model_extra:
        extras.update(model_extra)

    for key in _LINKEDIN_ACTOR_INPUT_KEYS:
        if key in extras and extras[key] is not None:
            actor_input[key] = extras[key]

    # Generic FetchParams fields (do not overwrite explicit extras)
    if params.query and "keywords" not in actor_input:
        actor_input["keywords"] = params.query
    if params.location and "location" not in actor_input:
        actor_input["location"] = params.location
    if params.limit is not None and "limit" not in actor_input:
        actor_input["limit"] = params.limit

    return actor_input


def map_linkedin_item(item: Any) -> NormalizedJob | None:
    """
    Map one LinkedIn dataset item to NormalizedJob.

    Returns None for malformed / incomplete items (missing id or title).
    Never fabricates missing optional fields.
    """
    if not isinstance(item, dict):
        logger.warning("Skipping malformed LinkedIn item (not an object)")
        return None

    source_job_id = _as_nonempty_str(item.get("id"))
    title = _as_nonempty_str(item.get("title"))
    if source_job_id is None or title is None:
        logger.warning(
            "Skipping LinkedIn item missing required id/title: keys=%s",
            list(item.keys())[:20],
        )
        return None

    salary = _map_salary(item.get("salary"))
    experience = _map_experience(item.get("experienceLevel"))
    posted_at = _parse_posted_at(item.get("postedDate"))

    # Prefer plain description; keep HTML only in raw_data
    description = _as_optional_str(item.get("description"))

    try:
        return NormalizedJob(
            source="linkedin",
            source_job_id=source_job_id,
            title=title,
            company=_as_optional_str(item.get("companyName")),
            company_url=_as_optional_str(item.get("companyUrl")),
            job_url=_as_optional_str(item.get("url")),
            description=description,
            location=_as_optional_str(item.get("location")),
            employment_type=_as_optional_str(item.get("contractType")),
            work_arrangement=None,
            salary=salary,
            experience=experience,
            skills=None,
            posted_at=posted_at,
            raw_data=dict(item),
            requirements=[],
        )
    except Exception:  # noqa: BLE001 — skip invalid mapped rows
        logger.exception("Failed to normalize LinkedIn item id=%s", source_job_id)
        return None


def _as_nonempty_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_optional_str(value: Any) -> str | None:
    return _as_nonempty_str(value)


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


def _map_experience(value: Any) -> dict[str, Any] | None:
    text = _as_optional_str(value)
    if text is None:
        return None
    return {"level": text}


def _parse_posted_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, (int, float)):
        # Heuristic: ms vs s timestamps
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
        # Support trailing Z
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
