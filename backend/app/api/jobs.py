"""Read-only job search endpoints over stored jobs (no external calls, no LLMs)."""

from __future__ import annotations

import html
import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from sqlalchemy import Float, Text, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job
from app.domain.locations import location_terms

router = APIRouter()

SNIPPET_LENGTH = 320
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_NUMBER_RE = r"^[0-9]+(\.[0-9]+)?$"


class ExperienceBucket(StrEnum):
    """Buckets over the stored years_min; jobs without years data never match one."""

    ENTRY = "0-2"
    MID = "2-5"
    SENIOR = "5-10"
    EXPERT = "10+"


_BUCKET_BOUNDS: dict[ExperienceBucket, tuple[float, float | None]] = {
    ExperienceBucket.ENTRY: (0, 2),
    ExperienceBucket.MID: (2, 5),
    ExperienceBucket.SENIOR: (5, 10),
    ExperienceBucket.EXPERT: (10, None),
}


class AlsoOn(BaseModel):
    source: str
    job_url: str | None


class JobOut(BaseModel):
    id: UUID
    title: str
    company: str | None
    location: str | None
    source: str
    job_url: str | None
    posted_at: datetime | None
    first_seen_at: datetime
    salary: dict[str, Any] | None
    skills: list[Any] | dict[str, Any] | None
    experience: dict[str, Any] | list[Any] | None
    employment_type: str | None
    work_arrangement: str | None
    description_snippet: str | None
    also_on: list[AlsoOn]


class JobSearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[JobOut]


class SourceCount(BaseModel):
    source: str
    count: int


def make_snippet(description: str | None, length: int = SNIPPET_LENGTH) -> str | None:
    """Plain-text excerpt of the stored description; None when there is none."""
    if not description:
        return None
    text = _SPACE_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", description))).strip()
    if not text:
        return None
    if len(text) <= length:
        return text
    cut = text[:length].rsplit(" ", 1)[0].rstrip(",.;:- ")
    return cut + "…"


_location_terms = location_terms


def _experience_years_min():
    raw = Job.experience["years_min"].astext
    return case(
        (
            func.jsonb_typeof(Job.experience) == "object",
            case((raw.op("~")(_NUMBER_RE), cast(raw, Float))),
        )
    )


def build_filters(
    *,
    q: str | None,
    location: str | None,
    sources: list[str],
    experience: ExperienceBucket | None,
    include_duplicates: bool,
) -> list[Any]:
    filters: list[Any] = []
    if not include_duplicates:
        filters.append(Job.canonical_job_id.is_(None))

    for token in (q or "").split():
        filters.append(
            or_(
                Job.title.icontains(token, autoescape=True),
                Job.company.icontains(token, autoescape=True),
                Job.description.icontains(token, autoescape=True),
                cast(Job.skills, Text).icontains(token, autoescape=True),
            )
        )

    if location and location.strip():
        terms = _location_terms(location)
        if terms:
            clauses = [Job.location.icontains(t, autoescape=True) for t in terms]
            if "remote" in terms:
                clauses.append(Job.work_arrangement == "remote")
            filters.append(or_(*clauses))

    if sources:
        filters.append(Job.source.in_(sources))

    if experience is not None:
        low, high = _BUCKET_BOUNDS[experience]
        years = _experience_years_min()
        filters.append(years >= low)
        if high is not None:
            filters.append(years < high)

    return filters


async def search_jobs(
    session: AsyncSession,
    *,
    q: str | None = None,
    location: str | None = None,
    sources: list[str] | None = None,
    experience: ExperienceBucket | None = None,
    include_duplicates: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> JobSearchResponse:
    filters = build_filters(
        q=q,
        location=location,
        sources=sources or [],
        experience=experience,
        include_duplicates=include_duplicates,
    )

    total = await session.scalar(select(func.count()).select_from(Job).where(*filters))
    rows = (
        (
            await session.execute(
                select(Job)
                .where(*filters)
                .order_by(
                    Job.posted_at.desc().nulls_last(),
                    Job.first_seen_at.desc(),
                    Job.id,
                )
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )

    also_on: dict[UUID, list[AlsoOn]] = {}
    ids = [job.id for job in rows]
    if ids and not include_duplicates:
        linked = (
            await session.execute(
                select(Job)
                .where(Job.canonical_job_id.in_(ids))
                .order_by(Job.first_seen_at, Job.source)
            )
        ).scalars()
        for dup in linked:
            also_on.setdefault(dup.canonical_job_id, []).append(
                AlsoOn(source=dup.source, job_url=dup.job_url)
            )

    items = [
        JobOut(
            id=job.id,
            title=job.title,
            company=job.company,
            location=job.location,
            source=job.source,
            job_url=job.job_url,
            posted_at=job.posted_at,
            first_seen_at=job.first_seen_at,
            salary=job.salary,
            skills=job.skills,
            experience=job.experience,
            employment_type=job.employment_type,
            work_arrangement=job.work_arrangement,
            description_snippet=make_snippet(job.description),
            also_on=also_on.get(job.id, []),
        )
        for job in rows
    ]
    return JobSearchResponse(total=total or 0, limit=limit, offset=offset, items=items)


@router.get("", response_model=JobSearchResponse)
async def list_jobs(
    request: Request,
    q: Annotated[str | None, Query(max_length=200, description="Keywords (all must match)")] = None,
    location: Annotated[str | None, Query(max_length=200)] = None,
    source: Annotated[list[str] | None, Query(description="Repeat to filter several sources")] = None,
    experience: ExperienceBucket | None = None,
    include_duplicates: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobSearchResponse:
    async with request.app.state.session_factory() as session:
        return await search_jobs(
            session,
            q=q,
            location=location,
            sources=source,
            experience=experience,
            include_duplicates=include_duplicates,
            limit=limit,
            offset=offset,
        )


@router.get("/sources", response_model=list[SourceCount])
async def list_job_sources(request: Request) -> list[SourceCount]:
    """Searchable sources with the number of stored (non-duplicate) jobs each."""
    async with request.app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(Job.source, func.count())
                .where(Job.canonical_job_id.is_(None))
                .group_by(Job.source)
            )
        ).all()
    counts = {source: count for source, count in rows}
    registry = getattr(request.app.state, "source_registry", None)
    registered = [k for k in registry.keys() if k != "fake"] if registry else []
    return [
        SourceCount(source=key, count=counts.get(key, 0))
        for key in sorted(set(registered) | set(counts))
    ]
