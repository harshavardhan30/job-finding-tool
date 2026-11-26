"""Job repository."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.job import Job
from app.db.models.job_requirement import JobRequirement
from app.domain.normalized_job import NormalizedJob, NormalizedRequirement


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_source_identity(self, source: str, source_job_id: str) -> Job | None:
        result = await self._session.execute(
            select(Job)
            .where(Job.source == source, Job.source_job_id == source_job_id)
            .options(selectinload(Job.requirements))
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, job_id: UUID) -> Job | None:
        result = await self._session.execute(
            select(Job).where(Job.id == job_id).options(selectinload(Job.requirements))
        )
        return result.scalar_one_or_none()

    async def list_by_canonical_url(
        self, canonical_url: str, *, exclude_source: str
    ) -> list[Job]:
        result = await self._session.execute(
            select(Job).where(
                Job.canonical_url == canonical_url,
                Job.source != exclude_source,
            )
        )
        return list(result.scalars().all())

    async def list_by_company_title(
        self, company_key: str, title_key: str, *, exclude_source: str
    ) -> list[Job]:
        result = await self._session.execute(
            select(Job).where(
                Job.company_key == company_key,
                Job.title_key == title_key,
                Job.source != exclude_source,
            )
        )
        return list(result.scalars().all())

    async def list_by_ids(self, job_ids: list[UUID]) -> list[Job]:
        if not job_ids:
            return []
        result = await self._session.execute(select(Job).where(Job.id.in_(job_ids)))
        return list(result.scalars().all())

    async def create_from_normalized(
        self,
        normalized: NormalizedJob,
        *,
        source_id: UUID | None,
        content_hash: str,
        seen_at: datetime | None = None,
    ) -> Job:
        now = seen_at or datetime.now(timezone.utc)
        job = Job(
            source_id=source_id,
            source=normalized.source,
            source_job_id=normalized.source_job_id,
            title=normalized.title,
            company=normalized.company,
            company_url=normalized.company_url,
            job_url=normalized.job_url,
            description=normalized.description,
            location=normalized.location,
            employment_type=normalized.employment_type,
            work_arrangement=normalized.work_arrangement,
            salary=normalized.salary,
            experience=normalized.experience,
            skills=normalized.skills,
            posted_at=normalized.posted_at,
            first_seen_at=now,
            last_seen_at=now,
            raw_data=normalized.raw_data,
            content_hash=content_hash,
            requirements=[
                self._to_requirement(req) for req in normalized.requirements
            ],
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def update_from_normalized(
        self,
        job: Job,
        normalized: NormalizedJob,
        *,
        content_hash: str,
        content_changed: bool,
        seen_at: datetime | None = None,
    ) -> Job:
        now = seen_at or datetime.now(timezone.utc)
        job.last_seen_at = now

        if content_changed:
            job.title = normalized.title
            job.company = normalized.company
            job.company_url = normalized.company_url
            job.job_url = normalized.job_url
            job.description = normalized.description
            job.location = normalized.location
            job.employment_type = normalized.employment_type
            job.work_arrangement = normalized.work_arrangement
            job.salary = normalized.salary
            job.experience = normalized.experience
            job.skills = normalized.skills
            job.posted_at = normalized.posted_at
            job.raw_data = normalized.raw_data
            job.content_hash = content_hash
            await self._replace_requirements(job.id, normalized.requirements)

        await self._session.flush()
        return job

    async def _replace_requirements(
        self,
        job_id: UUID,
        requirements: list[NormalizedRequirement],
    ) -> None:
        await self._session.execute(
            delete(JobRequirement).where(JobRequirement.job_id == job_id)
        )
        for req in requirements:
            self._session.add(self._to_requirement(req, job_id=job_id))
        await self._session.flush()

    @staticmethod
    def _to_requirement(
        req: NormalizedRequirement,
        *,
        job_id: UUID | None = None,
    ) -> JobRequirement:
        return JobRequirement(
            job_id=job_id,
            requirement_type=req.requirement_type,
            value=req.value,
            is_required=req.is_required,
            metadata_=req.metadata,
        )
