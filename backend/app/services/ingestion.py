"""Job ingestion orchestration."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.repositories.job_sources import JobSourceRepository
from app.queue.base import (
    IngestionRunMessage,
    IngestionRunRecord,
    JobQueue,
    RunStatus,
)
from app.services.deduplication import DeduplicationService, UpsertAction
from app.sources.base import FetchParams
from app.sources.registry import JobSourceRegistry


class IngestionService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        registry: JobSourceRegistry,
        queue: JobQueue,
    ) -> None:
        self._session_factory = session_factory
        self._registry = registry
        self._queue = queue

    async def start_run(self, source: str, params: dict[str, Any] | None = None) -> UUID:
        if not self._registry.has(source):
            raise KeyError(f"Unknown job source: {source}")

        run_id = uuid4()
        message = IngestionRunMessage(
            run_id=run_id,
            source=source,
            params=params or {},
        )
        await self._queue.enqueue(message)
        return run_id

    async def get_run(self, run_id: UUID) -> IngestionRunRecord | None:
        return await self._queue.get_run(run_id)

    async def process_message(self, message: IngestionRunMessage) -> IngestionRunRecord:
        record = await self._queue.get_run(message.run_id)
        if record is None:
            record = IngestionRunRecord(
                run_id=message.run_id,
                source=message.source,
                params=message.params,
                status=RunStatus.RUNNING,
                created_at=datetime.now(timezone.utc),
                started_at=datetime.now(timezone.utc),
            )
        else:
            record.status = RunStatus.RUNNING
            record.started_at = record.started_at or datetime.now(timezone.utc)

        await self._queue.update_run(record)

        try:
            adapter = self._registry.get(message.source)
            fetch_params = FetchParams.model_validate(message.params)
            jobs = await adapter.fetch(fetch_params)
            record.jobs_fetched = len(jobs)

            async with self._session_factory() as session:
                source_repo = JobSourceRepository(session)
                job_source = await source_repo.get_or_create(
                    key=adapter.key,
                    name=adapter.display_name,
                    adapter_class=adapter.__class__.__name__,
                )
                dedup = DeduplicationService(session)

                for normalized in jobs:
                    result = await dedup.upsert(
                        normalized,
                        source_id=job_source.id,
                    )
                    if result.action == UpsertAction.CREATED:
                        record.jobs_created += 1
                    elif result.action == UpsertAction.UPDATED:
                        record.jobs_updated += 1
                    else:
                        record.jobs_unchanged += 1
                    if result.fingerprint_collision:
                        record.fingerprint_collisions += 1

                await session.commit()

            record.status = RunStatus.SUCCEEDED
            record.finished_at = datetime.now(timezone.utc)
            record.error = None
        except Exception as exc:  # noqa: BLE001
            record.status = RunStatus.FAILED
            record.error = str(exc)
            record.finished_at = datetime.now(timezone.utc)

        await self._queue.update_run(record)
        return record
