"""CareerSiteJobSource fetch tests with mocked Apify client."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.db.models.job import Job
from app.integrations.apify.client import ApifyError
from app.queue.base import RunStatus
from app.queue.memory import InMemoryQueue
from app.services.ingestion import IngestionService
from app.sources.base import FetchParams
from app.sources.career_site import CareerSiteJobSource
from app.sources.registry import JobSourceRegistry, build_default_registry


def _item(job_id, title: str, **extra):
    data = {
        "id": job_id,
        "title": title,
        "organization": "Acme Startup",
        "url": f"https://boards.greenhouse.io/acme/jobs/{job_id}",
        "description_text": "Role description",
        "locations_derived": ["San Francisco, California, United States"],
        "ai_employment_type": ["FULL_TIME"],
        "date_posted": "2026-01-15T12:00:00",
    }
    data.update(extra)
    return data


@pytest.mark.asyncio
async def test_fetch_maps_multiple_jobs() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item(1, "Engineer A"),
            _item(2, "Engineer B"),
            {"title": "missing id"},
        ]
    )
    client.aclose = AsyncMock()

    source = CareerSiteJobSource(apify_client=client)
    jobs = await source.fetch(FetchParams(query="engineer", limit=10))

    assert len(jobs) == 2
    assert {j.source_job_id for j in jobs} == {"1", "2"}
    assert all(j.source == "career_site" for j in jobs)
    args = client.run_actor_and_get_items.await_args
    assert args.args[0] == "s3dtSTZSZWFtAVLn5"
    assert args.args[1]["titleSearch"] == ["engineer"]
    assert args.args[1]["limit"] == 10


@pytest.mark.asyncio
async def test_fetch_truncates_to_caller_limit() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[_item(i, f"Job {i}") for i in range(10)]
    )
    client.aclose = AsyncMock()

    source = CareerSiteJobSource(apify_client=client)
    jobs = await source.fetch(FetchParams(limit=3))

    assert len(jobs) == 3
    assert client.run_actor_and_get_items.await_args.args[1]["limit"] == 10


@pytest.mark.asyncio
async def test_fetch_empty_dataset() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(return_value=[])
    client.aclose = AsyncMock()

    source = CareerSiteJobSource(apify_client=client)
    assert await source.fetch() == []


@pytest.mark.asyncio
async def test_fetch_apify_failure_propagates() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        side_effect=ApifyError("Actor run failed")
    )
    client.aclose = AsyncMock()

    source = CareerSiteJobSource(apify_client=client)
    with pytest.raises(ApifyError, match="Actor run failed"):
        await source.fetch(FetchParams(query="x"))


def test_career_site_registered_in_default_registry() -> None:
    registry = build_default_registry()
    assert registry.has("career_site")
    assert isinstance(registry.get("career_site"), CareerSiteJobSource)


@pytest.mark.asyncio
async def test_career_site_ingestion_dedup_pipeline(session_factory) -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item(100, "Platform Engineer"),
            _item(100, "Platform Engineer"),
            _item(200, "Data Engineer", description_text="Warehouses"),
        ]
    )
    client.aclose = AsyncMock()

    registry = JobSourceRegistry()
    registry.register(CareerSiteJobSource(apify_client=client))
    queue = InMemoryQueue()
    service = IngestionService(
        session_factory=session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(service.process_message)

    run_id = await service.start_run(
        "career_site",
        {"query": "engineer", "location": "San Francisco, California, United States", "limit": 10},
    )
    await queue.drain()

    record = await service.get_run(run_id)
    assert record is not None
    assert record.status == RunStatus.SUCCEEDED
    assert record.jobs_fetched == 3
    assert record.jobs_created == 2
    assert record.jobs_unchanged == 1

    async with session_factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(Job).where(Job.source == "career_site")
        )
        assert count == 2

    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item(100, "Platform Engineer"),
            _item(200, "Data Engineer", description_text="Pipelines and dbt"),
        ]
    )
    run_id_2 = await service.start_run("career_site", {"query": "engineer"})
    await queue.drain()
    record_2 = await service.get_run(run_id_2)
    assert record_2 is not None
    assert record_2.status == RunStatus.SUCCEEDED
    assert record_2.jobs_created == 0
    assert record_2.jobs_updated == 1
    assert record_2.jobs_unchanged == 1
