"""Ranked job recommendations for the saved candidate profile."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job
from app.db.models.job_structured_requirements import JobStructuredRequirements
from app.domain.matching import MatchResult, match_job
from app.domain.requirements import EXTRACTOR_VERSION, JobRequirements, extract_requirements
from app.services.profiles import CandidateProfile

_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


class SortOrder(StrEnum):
    SCORE = "score"
    NEWEST = "newest"


class RecommendedJob(BaseModel):
    id: UUID
    title: str
    company: str | None
    location: str | None
    source: str
    job_url: str | None
    posted_at: datetime | None
    first_seen_at: datetime
    work_arrangement: str | None
    seniority: str | None
    salary_text: str | None
    important_requirements: list[str]
    match: MatchResult


class RecommendationsResponse(BaseModel):
    total: int
    limit: int
    offset: int
    profile_empty: bool
    items: list[RecommendedJob]


def extract_for_job(job: Job) -> JobRequirements:
    return extract_requirements(
        title=job.title,
        description=job.description,
        location=job.location,
        work_arrangement=job.work_arrangement,
        salary=job.salary,
        experience=job.experience,
        skills=job.skills,
    )


async def ensure_requirements(
    session: AsyncSession, jobs: list[Job]
) -> dict[UUID, JobRequirements]:
    """Requirements for every job, (re)extracting and storing any that are missing or stale."""
    if not jobs:
        return {}
    rows = {
        r.job_id: r
        for r in (
            await session.scalars(
                select(JobStructuredRequirements).where(
                    JobStructuredRequirements.job_id.in_([j.id for j in jobs])
                )
            )
        ).all()
    }
    result: dict[UUID, JobRequirements] = {}
    fresh: list[dict[str, Any]] = []
    for job in jobs:
        row = rows.get(job.id)
        if row and row.content_hash == job.content_hash and row.extractor_version == EXTRACTOR_VERSION:
            result[job.id] = JobRequirements.model_validate(row.data)
            continue
        req = extract_for_job(job)
        result[job.id] = req
        fresh.append(
            {
                "job_id": job.id,
                "content_hash": job.content_hash,
                "extractor_version": EXTRACTOR_VERSION,
                "data": req.model_dump(mode="json"),
            }
        )
    if fresh:
        stmt = insert(JobStructuredRequirements).values(fresh)
        stmt = stmt.on_conflict_do_update(
            index_elements=["job_id"],
            set_={
                "content_hash": stmt.excluded.content_hash,
                "extractor_version": stmt.excluded.extractor_version,
                "data": stmt.excluded.data,
                "extracted_at": datetime.now(timezone.utc),
            },
        )
        await session.execute(stmt)
        await session.commit()
    return result


def _fmt(n: float) -> str:
    return str(int(n)) if float(n).is_integer() else f"{n:g}"


def _years_text(req: JobRequirements) -> str | None:
    lo, hi = req.experience_years_min, req.experience_years_max
    if lo is not None and hi is not None:
        return f"{_fmt(lo)}-{_fmt(hi)} years of experience"
    if lo is not None:
        return f"{_fmt(lo)}+ years of experience"
    return f"Up to {_fmt(hi)} years of experience" if hi is not None else None


def important_requirements(req: JobRequirements) -> list[str]:
    items = [_years_text(req)]
    if req.education_level:
        items.append(f"{req.education_level.replace('_', ' ').capitalize()} degree")
    items += req.must_have[:3]
    return [i for i in items if i][:5]


def _salary_text(req: JobRequirements) -> str | None:
    s = req.salary
    if s is None:
        return None
    if s.raw:
        return s.raw
    cur = f"{s.currency} " if s.currency else ""
    if s.min is not None and s.max is not None:
        return f"{cur}{s.min:,.0f} - {s.max:,.0f} / year"
    if s.min is not None:
        return f"{cur}{s.min:,.0f}+ / year"
    return f"Up to {cur}{s.max:,.0f} / year" if s.max is not None else None


def _newest_key(row: tuple[Job, JobRequirements, MatchResult]) -> tuple[datetime, datetime]:
    return (row[0].posted_at or _EPOCH, row[0].first_seen_at)


async def recommend(
    session: AsyncSession,
    profile: CandidateProfile,
    *,
    min_score: int = 0,
    sort: SortOrder = SortOrder.SCORE,
    limit: int = 20,
    offset: int = 0,
) -> RecommendationsResponse:
    if not (profile.target_roles or profile.skills):
        return RecommendationsResponse(
            total=0, limit=limit, offset=offset, profile_empty=True, items=[]
        )

    jobs = list((await session.scalars(select(Job).where(Job.canonical_job_id.is_(None)))).all())
    reqs = await ensure_requirements(session, jobs)

    scored = []
    for job in jobs:
        result = match_job(profile, job.title, reqs[job.id])
        if result.score >= min_score:
            scored.append((job, reqs[job.id], result))

    scored.sort(key=_newest_key, reverse=True)  # newest first; also the tie-break for score
    if sort is SortOrder.SCORE:
        scored.sort(key=lambda row: row[2].score, reverse=True)  # stable sort keeps the tie-break

    items = [
        RecommendedJob(
            id=job.id,
            title=job.title,
            company=job.company,
            location=job.location,
            source=job.source,
            job_url=job.job_url,
            posted_at=job.posted_at,
            first_seen_at=job.first_seen_at,
            work_arrangement=req.work_arrangement,
            seniority=req.seniority,
            salary_text=_salary_text(req),
            important_requirements=important_requirements(req),
            match=result,
        )
        for job, req, result in scored[offset : offset + limit]
    ]
    return RecommendationsResponse(
        total=len(scored), limit=limit, offset=offset, profile_empty=False, items=items
    )
