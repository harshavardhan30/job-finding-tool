"""In-process async queue for development and tests."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from uuid import UUID

from app.queue.base import (
    IngestionRunMessage,
    IngestionRunRecord,
    JobQueue,
    RunStatus,
)

Handler = Callable[[IngestionRunMessage], Awaitable[None]]


class InMemoryQueue(JobQueue):
    def __init__(self, handler: Handler | None = None) -> None:
        self._handler = handler
        self._runs: dict[UUID, IngestionRunRecord] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def set_handler(self, handler: Handler) -> None:
        self._handler = handler

    async def enqueue(self, message: IngestionRunMessage) -> None:
        record = IngestionRunRecord(
            run_id=message.run_id,
            source=message.source,
            params=message.params,
            status=RunStatus.QUEUED,
            created_at=datetime.now(timezone.utc),
        )
        self._runs[message.run_id] = record

        if self._handler is None:
            return

        task = asyncio.create_task(self._process(message))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _process(self, message: IngestionRunMessage) -> None:
        assert self._handler is not None
        record = self._runs[message.run_id]
        record.status = RunStatus.RUNNING
        record.started_at = datetime.now(timezone.utc)
        try:
            await self._handler(message)
            # Handler updates counters; ensure terminal status if still running
            current = self._runs[message.run_id]
            if current.status == RunStatus.RUNNING:
                current.status = RunStatus.SUCCEEDED
                current.finished_at = datetime.now(timezone.utc)
        except Exception as exc:  # noqa: BLE001 — record failure for status API
            current = self._runs[message.run_id]
            current.status = RunStatus.FAILED
            current.error = str(exc)
            current.finished_at = datetime.now(timezone.utc)

    async def get_run(self, run_id: UUID) -> IngestionRunRecord | None:
        return self._runs.get(run_id)

    async def update_run(self, record: IngestionRunRecord) -> None:
        self._runs[record.run_id] = record

    async def drain(self) -> None:
        """Await all in-flight tasks (tests)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
