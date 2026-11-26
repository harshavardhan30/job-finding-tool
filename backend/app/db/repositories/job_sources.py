"""Job source repository."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job_source import JobSource


class JobSourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_key(self, key: str) -> JobSource | None:
        result = await self._session.execute(select(JobSource).where(JobSource.key == key))
        return result.scalar_one_or_none()

    async def get_or_create(
        self,
        *,
        key: str,
        name: str,
        adapter_class: str | None = None,
        config: dict | None = None,
    ) -> JobSource:
        existing = await self.get_by_key(key)
        if existing is not None:
            return existing

        source = JobSource(
            key=key,
            name=name,
            adapter_class=adapter_class,
            is_active=True,
            config=config,
        )
        self._session.add(source)
        await self._session.flush()
        return source

    async def get_by_id(self, source_id: UUID) -> JobSource | None:
        return await self._session.get(JobSource, source_id)
