"""Career Site Job Listing API source via Apify actor fantastic-jobs/career-site-job-listing-api."""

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

# Actor-side minimum for `limit`.
_ACTOR_MIN_LIMIT = 10

_CAREER_SITE_ACTOR_INPUT_KEYS = frozenset(
    {
        "timeRange",
        "limit",
        "includeCompanyDetails",
        "titleSearch",
        "titleExclusionSearch",
        "locationSearch",
        "locationExclusionSearch",
        "descriptionSearch",
        "descriptionExclusionSearch",
        "organizationSearch",
        "organizationExclusionSearch",
        "domainFilter",
        "domainExclusionFilter",
        "descriptionType",
        "ats",
        "atsExclusionFilter",
        "aiEmploymentTypeFilter",
        "aiWorkArrangementFilter",
        "hasSalary",
        "aiExperienceLevelFilter",
        "aiVisaSponsorshipFilter",
        "aiTaxonomiesFilter",
        "aiTaxonomiesPrimaryFilter",
        "aiTaxonomiesExclusionFilter",
        "populateAiRemoteLocation",
        "populateAiRemoteLocationDerived",
        "removeAgency",
        "liIndustryFilter",
        "liOrganizationEmployeesLte",
        "liOrganizationEmployeesGte",
        "datePostedAfter",
        "liIndustryExclusionFilter",
        "liOrganizationSizeFilter",
        "aiLanguageFilter",
        "hasNoLocation",
    }
)

_WORK_ARRANGEMENT_MAP = {
    "on-site": "onsite",
    "onsite": "onsite",
    "hybrid": "hybrid",
    "remote ok": "remote",
    "remote solely": "remote",
    "remote": "remote",
}

_EXPERIENCE_RANGE_RE = re.compile(r"^\s*(\d+)\s*-\s*(\d+)\s*$")
_EXPERIENCE_OPEN_RE = re.compile(r"^\s*(\d+)\s*\+\s*$")


class CareerSiteJobSource(JobSource):
    key = "career_site"
    display_name = "Career Site Job Listing API (Apify)"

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
            run_input = build_career_site_actor_input(params)
            items = await client.run_actor_and_get_items(
                self._settings.apify_career_site_actor_id,
                run_input,
            )
        finally:
            if owns_client:
                await client.aclose()

        if not items:
            logger.info("Career site Apify run returned empty dataset")
            return []

        # The actor cannot return fewer than its minimum; honour a smaller caller limit here.
        if params.limit is not None and len(items) > params.limit:
            items = items[: params.limit]

        jobs: list[NormalizedJob] = []
        for item in items:
            mapped = map_career_site_item(item)
            if mapped is not None:
                jobs.append(mapped)

        logger.info(
            "Career site source normalized %s/%s dataset items", len(jobs), len(items)
        )
        return jobs

    def _build_client(self) -> ApifyClient:
        token = self._settings.apify_api_token
        if not token:
            raise ApifyError(
                "APIFY_API_TOKEN is not configured; cannot run career site scraper"
            )
        return ApifyClient(
            token=token,
            base_url=self._settings.apify_base_url,
            timeout_seconds=self._settings.apify_timeout_seconds,
            poll_interval_seconds=self._settings.apify_poll_interval_seconds,
        )


def build_career_site_actor_input(params: FetchParams) -> dict[str, Any]:
    """
    Map generic FetchParams (+ extras) onto the actor input schema.

    `query` -> titleSearch, `location` -> locationSearch (the actor wants the exact
    'City, State/Region, Country' phrase), `limit` -> limit (actor minimum is 10).
    """
    actor_input: dict[str, Any] = {}

    extras: dict[str, Any] = {}
    if params.extra:
        extras.update(params.extra)
    model_extra = getattr(params, "__pydantic_extra__", None) or {}
    if model_extra:
        extras.update(model_extra)

    for key in _CAREER_SITE_ACTOR_INPUT_KEYS:
        if key in extras and extras[key] is not None:
            actor_input[key] = extras[key]

    actor_input.setdefault("includeCompanyDetails", True)

    if params.query and "titleSearch" not in actor_input:
        actor_input["titleSearch"] = [params.query]
    if params.location and "locationSearch" not in actor_input:
        actor_input["locationSearch"] = [params.location]
    if params.limit is not None and "limit" not in actor_input:
        actor_input["limit"] = max(params.limit, _ACTOR_MIN_LIMIT)

    return actor_input


def map_career_site_item(item: Any) -> NormalizedJob | None:
    """
    Map one dataset item to NormalizedJob.

    Returns None for malformed / incomplete items (missing id or title).
    Never fabricates missing optional fields.
    """
    if not isinstance(item, dict):
        logger.warning("Skipping malformed career site item (not an object)")
        return None

    source_job_id = _as_optional_str(item.get("id"))
    title = _as_optional_str(item.get("title"))
    if source_job_id is None or title is None:
        logger.warning(
            "Skipping career site item missing required id/title: keys=%s",
            list(item.keys())[:20],
        )
        return None

    try:
        return NormalizedJob(
            source="career_site",
            source_job_id=source_job_id,
            title=title,
            company=_as_optional_str(item.get("organization")),
            company_url=_as_optional_str(
                item.get("org_linkedin_website") or item.get("organization_url")
            ),
            job_url=_as_optional_str(item.get("url")),
            description=_as_optional_str(
                item.get("description_text") or item.get("description_html")
            ),
            location=_extract_location(item),
            employment_type=_extract_employment_type(item),
            work_arrangement=_map_work_arrangement(item.get("ai_work_arrangement")),
            salary=_map_salary(item),
            experience=_map_experience(item.get("ai_experience_level")),
            skills=_extract_skills(item.get("ai_key_skills")),
            posted_at=_parse_posted_at(item.get("date_posted")),
            raw_data=dict(item),
            requirements=[],
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to normalize career site item id=%s", source_job_id)
        return None


def _extract_location(item: dict[str, Any]) -> str | None:
    for key in ("locations_derived", "locations_alt"):
        value = item.get(key)
        if isinstance(value, list):
            labels = [t for t in (_as_optional_str(v) for v in value) if t]
            if labels:
                return " / ".join(labels)
    return None


def _extract_employment_type(item: dict[str, Any]) -> str | None:
    for key in ("ai_employment_type", "employment_type"):
        value = item.get(key)
        if isinstance(value, list):
            labels = [t for t in (_as_optional_str(v) for v in value) if t]
            if labels:
                return ", ".join(labels)
        else:
            text = _as_optional_str(value)
            if text:
                return text
    return None


def _map_work_arrangement(value: Any) -> str | None:
    text = _as_optional_str(value)
    if text is None:
        return None
    return _WORK_ARRANGEMENT_MAP.get(text.lower(), text.lower())


def _map_salary(item: dict[str, Any]) -> dict[str, Any] | None:
    salary: dict[str, Any] = {}
    for src, dest in (
        ("ai_salary_min_value", "min"),
        ("ai_salary_max_value", "max"),
        ("ai_salary_value", "value"),
        ("ai_salary_currency", "currency"),
        ("ai_salary_unit_text", "unit"),
    ):
        value = item.get(src)
        if value is not None and value != "":
            salary[dest] = value

    # Publisher-supplied schema.org MonetaryAmount, when the employer provided one.
    raw = item.get("salary")
    if isinstance(raw, dict) and raw:
        salary["raw"] = raw
        value = raw.get("value") if isinstance(raw.get("value"), dict) else {}
        for dest, candidates in (
            ("min", (value.get("minValue"),)),
            ("max", (value.get("maxValue"),)),
            ("currency", (raw.get("currency"),)),
            ("unit", (value.get("unitText"),)),
        ):
            for candidate in candidates:
                if candidate not in (None, "") and dest not in salary:
                    salary[dest] = candidate

    return salary or None


def _map_experience(value: Any) -> dict[str, Any] | None:
    text = _as_optional_str(value)
    if text is None:
        return None
    exp: dict[str, Any] = {"level": text}
    ranged = _EXPERIENCE_RANGE_RE.match(text)
    if ranged:
        exp["years_min"] = int(ranged.group(1))
        exp["years_max"] = int(ranged.group(2))
        return exp
    open_ended = _EXPERIENCE_OPEN_RE.match(text)
    if open_ended:
        exp["years_min"] = int(open_ended.group(1))
    return exp


def _extract_skills(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    skills = [t for t in (_as_optional_str(v) for v in value) if t]
    return skills or None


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
