"""Y Combinator (Work at a Startup) jobs source via Apify actor memo23/y-combinator-scraper."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from app.config import Settings, get_settings
from app.domain.normalized_job import NormalizedJob
from app.integrations.apify.client import ApifyClient, ApifyError
from app.sources.base import FetchParams, JobSource

logger = logging.getLogger(__name__)

_YC_ACTOR_INPUT_KEYS = frozenset(
    {
        "startUrls",
        "mode",
        "role",
        "location",
        "maxItems",
        "monitoringMode",
        "maxConcurrency",
        "minConcurrency",
        "maxRequestRetries",
        "proxy",
    }
)

# The actor only accepts these slugs for the Jobs-mode filters.
_YC_ROLES = frozenset(
    {
        "software-engineer",
        "designer",
        "product-manager",
        "operations",
        "marketing",
        "sales-manager",
        "recruiting-hr",
        "support",
        "science",
    }
)
_YC_LOCATIONS = frozenset(
    {
        "san-francisco",
        "new-york",
        "los-angeles",
        "seattle",
        "austin",
        "chicago",
        "india",
        "remote",
    }
)

_YEARS_RE = re.compile(r"(\d+)\s*\+?\s*(?:years?|yrs?)", re.IGNORECASE)


class YCJobSource(JobSource):
    key = "yc"
    display_name = "Y Combinator Jobs (Apify)"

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
            run_input = build_yc_actor_input(params)
            items = await client.run_actor_and_get_items(
                self._settings.apify_yc_actor_id,
                run_input,
            )
        finally:
            if owns_client:
                await client.aclose()

        if not items:
            logger.info("YC Apify run returned empty dataset")
            return []

        jobs: list[NormalizedJob] = []
        for item in items:
            mapped = map_yc_item(item)
            if mapped is not None:
                jobs.append(mapped)

        logger.info("YC source normalized %s/%s dataset items", len(jobs), len(items))
        return jobs

    def _build_client(self) -> ApifyClient:
        token = self._settings.apify_api_token
        if not token:
            raise ApifyError("APIFY_API_TOKEN is not configured; cannot run YC scraper")
        return ApifyClient(
            token=token,
            base_url=self._settings.apify_base_url,
            timeout_seconds=self._settings.apify_timeout_seconds,
            poll_interval_seconds=self._settings.apify_poll_interval_seconds,
        )


def build_yc_actor_input(params: FetchParams) -> dict[str, Any]:
    """
    Map generic FetchParams (+ extras) onto the YC actor input schema.

    The actor's `role` / `location` filters are fixed enums, so `query` and
    `location` are only forwarded when they match a supported slug.
    """
    actor_input: dict[str, Any] = {}

    extras: dict[str, Any] = {}
    if params.extra:
        extras.update(params.extra)
    model_extra = getattr(params, "__pydantic_extra__", None) or {}
    if model_extra:
        extras.update(model_extra)

    for key in _YC_ACTOR_INPUT_KEYS:
        if key in extras and extras[key] is not None:
            actor_input[key] = extras[key]

    actor_input.setdefault("mode", "jobs")

    if params.query and "role" not in actor_input:
        role = _slugify(params.query)
        if role in _YC_ROLES:
            actor_input["role"] = role
        else:
            logger.warning(
                "YC actor has no free-text search; ignoring query=%r (supported roles: %s)",
                params.query,
                sorted(_YC_ROLES),
            )
    if params.location and "location" not in actor_input:
        location = _slugify(params.location)
        if location in _YC_LOCATIONS:
            actor_input["location"] = location
        else:
            logger.warning(
                "Unsupported YC location %r; ignoring (supported: %s)",
                params.location,
                sorted(_YC_LOCATIONS),
            )
    if params.limit is not None and "maxItems" not in actor_input:
        actor_input["maxItems"] = params.limit

    return actor_input


def map_yc_item(item: Any) -> NormalizedJob | None:
    """
    Map one YC dataset item to NormalizedJob.

    Returns None for malformed / incomplete items (missing id or title).
    Never fabricates missing optional fields.
    """
    if not isinstance(item, dict):
        logger.warning("Skipping malformed YC item (not an object)")
        return None

    source_job_id = _as_optional_str(item.get("jobId") or item.get("id"))
    title = _as_optional_str(item.get("title"))
    if source_job_id is None or title is None:
        logger.warning(
            "Skipping YC item missing required jobId/title: keys=%s",
            list(item.keys())[:20],
        )
        return None

    location = _as_optional_str(item.get("location"))

    try:
        return NormalizedJob(
            source="yc",
            source_job_id=source_job_id,
            title=title,
            company=_as_optional_str(item.get("companyName")),
            company_url=_as_optional_str(
                item.get("companyWebsite") or item.get("companyUrl")
            ),
            job_url=_as_optional_str(item.get("url")),
            description=_as_optional_str(item.get("description")),
            location=location,
            employment_type=_as_optional_str(item.get("jobType")),
            work_arrangement=_map_work_arrangement(location),
            salary=_map_salary(item),
            experience=_map_experience(item.get("experience")),
            skills=None,
            posted_at=_parse_posted_at(item.get("datePosted")),
            raw_data=dict(item),
            requirements=[],
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to normalize YC item id=%s", source_job_id)
        return None


def _map_work_arrangement(location: str | None) -> str | None:
    """'remote' only when every listed location is remote; YC exposes nothing else."""
    if location is None:
        return None
    parts = [p.strip() for p in location.split("/") if p.strip()]
    if parts and all(p.lower().startswith("remote") for p in parts):
        return "remote"
    return None


def _map_salary(item: dict[str, Any]) -> dict[str, Any] | None:
    salary: dict[str, Any] = {}
    raw = _as_optional_str(item.get("salaryRange"))
    if raw is not None:
        salary["raw"] = raw
    for src, dest in (
        ("salaryMin", "min"),
        ("salaryMax", "max"),
        ("salaryCurrency", "currency"),
    ):
        value = item.get(src)
        if value is not None and value != "":
            salary[dest] = value
    equity = _as_optional_str(item.get("equity"))
    if equity is not None:
        salary["equity"] = equity
    return salary or None


def _map_experience(value: Any) -> dict[str, Any] | None:
    text = _as_optional_str(value)
    if text is None:
        return None
    exp: dict[str, Any] = {"raw": text}
    match = _YEARS_RE.search(text)
    if match:
        exp["years_min"] = int(match.group(1))
    return exp


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")


def _as_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_posted_at(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
