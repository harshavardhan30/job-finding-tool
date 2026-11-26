"""Profile-driven job discovery.

Discovery only decides *what to ask each source for*. Every fetch goes through
``IngestionService.process_message`` so adapters, normalization and the
deduplication pipeline run exactly as they do for a manual ingestion run.
"""

from __future__ import annotations

import asyncio
import itertools
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models.discovery_run import DiscoveryRun
from app.queue.base import IngestionRunMessage, RunStatus
from app.services.ingestion import IngestionService
from app.services.profiles import (
    CandidateProfile,
    DiscoverySettings,
    get_or_create_user,
    load_profile,
)
from app.sources.registry import JobSourceRegistry

# Sources that are not real discovery channels (dev/test fixtures).
NON_DISCOVERY_SOURCES = frozenset({"fake"})
# Each query is a billable scraper run, so bound the roles x locations fan-out.
MAX_QUERIES_PER_SOURCE = 6
# Apify plans cap concurrent actor runs (5 on the free plan); stay safely below it.
MAX_CONCURRENT_SOURCES = 3


class DiscoveryError(Exception):
    """Raised when discovery cannot start."""


class DiscoveryBusyError(DiscoveryError):
    """Raised when a discovery run is already in progress."""


class DiscoveryConfig(BaseModel):
    roles: list[str]
    locations: list[str]
    experience_min_years: int | None = None
    experience_max_years: int | None = None
    sources: list[str]
    limit_per_query: int


class SourceResult(BaseModel):
    source: str
    queries: int = 0
    queries_skipped: int = 0
    fetched: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: list[str] = Field(default_factory=list)


class DiscoveryRunResult(BaseModel):
    id: UUID
    status: str
    started_at: datetime
    finished_at: datetime
    config: DiscoveryConfig
    results: list[SourceResult]
    total_fetched: int
    total_created: int
    total_updated: int
    total_unchanged: int


def build_queries(config: DiscoveryConfig) -> tuple[list[tuple[str, str | None]], int]:
    """Role x location pairs (location None when the profile has none), plus skipped count."""
    locations: list[str | None] = list(config.locations) or [None]
    pairs = list(itertools.product(config.roles, locations))
    return pairs[:MAX_QUERIES_PER_SOURCE], max(0, len(pairs) - MAX_QUERIES_PER_SOURCE)


def _status(results: list[SourceResult]) -> str:
    if not any(r.errors for r in results):
        return "succeeded"
    if all(r.errors and r.fetched == 0 for r in results):
        return "failed"
    return "partial"


def _to_result(row: DiscoveryRun) -> DiscoveryRunResult:
    results = [SourceResult.model_validate(r) for r in row.results]
    return DiscoveryRunResult(
        id=row.id,
        status=row.status,
        started_at=row.started_at,
        finished_at=row.finished_at,
        config=DiscoveryConfig.model_validate(row.config),
        results=results,
        total_fetched=row.total_fetched,
        total_created=row.total_created,
        total_updated=sum(r.updated for r in results),
        total_unchanged=row.total_unchanged,
    )


class DiscoveryService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        registry: JobSourceRegistry,
        ingestion: IngestionService,
        user_email: str,
    ) -> None:
        self._session_factory = session_factory
        self._registry = registry
        self._ingestion = ingestion
        self._user_email = user_email
        self._lock = asyncio.Lock()

    def available_sources(self) -> list[str]:
        return [k for k in self._registry.keys() if k not in NON_DISCOVERY_SOURCES]

    def build_config(
        self, profile: CandidateProfile, saved: DiscoverySettings
    ) -> DiscoveryConfig:
        available = self.available_sources()
        selected = [s for s in saved.sources if s in available] or available
        return DiscoveryConfig(
            roles=profile.target_roles,
            locations=profile.locations,
            experience_min_years=profile.experience_min_years,
            experience_max_years=profile.experience_max_years,
            sources=selected,
            limit_per_query=saved.limit_per_query,
        )

    async def load_config(self, session: AsyncSession) -> DiscoveryConfig:
        user = await get_or_create_user(session, self._user_email)
        profile, saved = await load_profile(session, user)
        return self.build_config(profile, saved)

    async def last_run(self, session: AsyncSession) -> DiscoveryRunResult | None:
        user = await get_or_create_user(session, self._user_email)
        row = await session.scalar(
            select(DiscoveryRun)
            .where(DiscoveryRun.user_id == user.id)
            .order_by(DiscoveryRun.finished_at.desc())
            .limit(1)
        )
        return _to_result(row) if row else None

    async def run(self) -> DiscoveryRunResult:
        if self._lock.locked():
            raise DiscoveryBusyError("A discovery run is already in progress")
        async with self._lock:
            async with self._session_factory() as session:
                user = await get_or_create_user(session, self._user_email)
                profile, saved = await load_profile(session, user)
                await session.commit()
                user_id = user.id
            config = self.build_config(profile, saved)
            if not config.roles:
                raise DiscoveryError(
                    "Add at least one target role to your profile before running discovery"
                )

            started_at = datetime.now(timezone.utc)
            gate = asyncio.Semaphore(MAX_CONCURRENT_SOURCES)

            async def guarded(source: str) -> SourceResult:
                async with gate:
                    return await self._run_source(source, config)

            results = await asyncio.gather(*(guarded(s) for s in config.sources))
            finished_at = datetime.now(timezone.utc)

            row = DiscoveryRun(
                id=uuid4(),
                user_id=user_id,
                started_at=started_at,
                finished_at=finished_at,
                status=_status(results),
                config=config.model_dump(),
                results=[r.model_dump() for r in results],
                total_fetched=sum(r.fetched for r in results),
                total_created=sum(r.created for r in results),
                total_unchanged=sum(r.unchanged for r in results),
            )
            async with self._session_factory() as session:
                session.add(row)
                await session.commit()
            return _to_result(row)

    async def _run_source(self, source: str, config: DiscoveryConfig) -> SourceResult:
        result = SourceResult(source=source)
        queries, skipped = build_queries(config)
        result.queries_skipped = skipped
        for role, location in queries:
            params: dict[str, Any] = {"query": role, "limit": config.limit_per_query}
            if location:
                params["location"] = location
            label = f"{role} @ {location}" if location else role
            result.queries += 1
            try:
                record = await self._ingestion.process_message(
                    IngestionRunMessage(run_id=uuid4(), source=source, params=params)
                )
            except Exception as exc:  # noqa: BLE001 - one source must not sink the run
                result.errors.append(f"{label}: {exc}")
                continue
            result.fetched += record.jobs_fetched
            result.created += record.jobs_created
            result.updated += record.jobs_updated
            result.unchanged += record.jobs_unchanged
            if record.status != RunStatus.SUCCEEDED:
                result.errors.append(f"{label}: {record.error or 'run failed'}")
        return result
