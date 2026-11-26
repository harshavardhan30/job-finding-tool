"""Queue protocol for asynchronous ingestion runs."""

from abc import ABC, abstractmethod
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class IngestionRunMessage(BaseModel):
    run_id: UUID
    source: str
    params: dict[str, Any] = Field(default_factory=dict)


class IngestionRunRecord(BaseModel):
    run_id: UUID
    source: str
    params: dict[str, Any] = Field(default_factory=dict)
    status: RunStatus = RunStatus.QUEUED
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    jobs_fetched: int = 0
    jobs_created: int = 0
    jobs_updated: int = 0
    jobs_unchanged: int = 0
    fingerprint_collisions: int = 0


class JobQueue(ABC):
    """
    Async processing boundary for Apify / long-running acquisition.

    v1: InMemoryQueue. Later: Redis/ARQ without changing callers.
    """

    @abstractmethod
    async def enqueue(self, message: IngestionRunMessage) -> None: ...

    @abstractmethod
    async def get_run(self, run_id: UUID) -> IngestionRunRecord | None: ...

    @abstractmethod
    async def update_run(self, record: IngestionRunRecord) -> None: ...
