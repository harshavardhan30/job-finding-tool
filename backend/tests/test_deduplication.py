"""Deduplication / upsert tests."""

import pytest
from sqlalchemy import select

from app.db.models.job import Job
from app.db.repositories.job_sources import JobSourceRepository
from app.domain.normalized_job import NormalizedJob
from app.services.deduplication import DeduplicationService, UpsertAction


def _job(**overrides) -> NormalizedJob:
    base = {
        "source": "fake",
        "source_job_id": "dup-1",
        "title": "Backend Engineer",
        "company": "Acme",
        "location": "Remote",
        "description": "Build APIs",
        "raw_data": {"id": "dup-1"},
    }
    base.update(overrides)
    return NormalizedJob(**base)


@pytest.mark.asyncio
async def test_upsert_creates_then_unchanged_then_updated(db_session) -> None:
    sources = JobSourceRepository(db_session)
    source = await sources.get_or_create(key="fake", name="Fake")
    dedup = DeduplicationService(db_session)

    first = await dedup.upsert(_job(), source_id=source.id)
    assert first.action == UpsertAction.CREATED
    first_seen = first.job.first_seen_at

    second = await dedup.upsert(_job(), source_id=source.id)
    assert second.action == UpsertAction.UNCHANGED
    assert second.job.id == first.job.id
    assert second.job.first_seen_at == first_seen
    assert second.job.last_seen_at >= first.job.last_seen_at

    third = await dedup.upsert(
        _job(description="Build APIs and workers"),
        source_id=source.id,
    )
    assert third.action == UpsertAction.UPDATED
    assert third.job.id == first.job.id
    assert third.job.description == "Build APIs and workers"
    assert third.job.first_seen_at == first_seen

    await db_session.commit()

    result = await db_session.execute(select(Job))
    jobs = result.scalars().all()
    assert len(jobs) == 1


@pytest.mark.asyncio
async def test_fingerprint_collision_flagged_within_batch(db_session) -> None:
    sources = JobSourceRepository(db_session)
    source = await sources.get_or_create(key="fake", name="Fake")
    dedup = DeduplicationService(db_session)

    a = await dedup.upsert(
        _job(source_job_id="a", title="Same Role", company="Acme", location="Remote"),
        source_id=source.id,
    )
    b = await dedup.upsert(
        _job(source_job_id="b", title="Same Role", company="Acme", location="Remote"),
        source_id=source.id,
    )
    assert a.fingerprint == b.fingerprint
    assert a.fingerprint_collision is False
    assert b.fingerprint_collision is True
    await db_session.commit()
