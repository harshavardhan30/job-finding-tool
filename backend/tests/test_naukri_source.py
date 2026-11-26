"""NaukriJobSource fetch tests with mocked Apify client."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.db.models.job import Job
from app.integrations.apify.client import ApifyError
from app.queue.base import RunStatus
from app.queue.memory import InMemoryQueue
from app.services.ingestion import IngestionService
from app.sources.base import FetchParams
from app.sources.naukri import NaukriJobSource
from app.sources.registry import JobSourceRegistry, build_default_registry


def _item(job_id: str, title: str, **extra):
    data = {
        "id": job_id,
        "title": title,
        "company": {"name": "Acme", "websiteUrl": "https://acme.example"},
        "url": f"https://www.naukri.com/job-listings-{job_id}",
        "description": {"short": "Role description"},
        "locations": [{"label": "Bengaluru"}],
        "employmentType": "Full Time, Permanent",
        "createdDate": 1_700_000_000_000,
        "skills": {"preferred": ["Python"]},
    }
    data.update(extra)
    return data


@pytest.mark.asyncio
async def test_fetch_maps_multiple_jobs() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("1", "Engineer A"),
            _item("2", "Engineer B"),
            {"title": "missing id"},
        ]
    )
    client.aclose = AsyncMock()

    source = NaukriJobSource(apify_client=client)
    jobs = await source.fetch(FetchParams(query="engineer", limit=10))

    assert len(jobs) == 2
    assert {j.source_job_id for j in jobs} == {"1", "2"}
    assert all(j.source == "naukri" for j in jobs)
    assert all(j.raw_data is not None for j in jobs)
    args = client.run_actor_and_get_items.await_args
    assert args.args[1]["keywords"] == "engineer"
    assert args.args[1]["limit"] == 10


@pytest.mark.asyncio
async def test_fetch_empty_dataset() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(return_value=[])
    client.aclose = AsyncMock()

    source = NaukriJobSource(apify_client=client)
    assert await source.fetch() == []


@pytest.mark.asyncio
async def test_fetch_apify_failure_propagates() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        side_effect=ApifyError("Actor run failed")
    )
    client.aclose = AsyncMock()

    source = NaukriJobSource(apify_client=client)
    with pytest.raises(ApifyError, match="Actor run failed"):
        await source.fetch(FetchParams(query="x"))


def test_naukri_registered_in_default_registry() -> None:
    registry = build_default_registry()
    assert registry.has("naukri")
    assert isinstance(registry.get("naukri"), NaukriJobSource)


@pytest.mark.asyncio
async def test_naukri_ingestion_dedup_pipeline(session_factory) -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("nk-100", "Platform Engineer"),
            _item("nk-100", "Platform Engineer"),
            _item("nk-200", "Data Engineer", description={"short": "Warehouses"}),
        ]
    )
    client.aclose = AsyncMock()

    registry = JobSourceRegistry()
    registry.register(NaukriJobSource(apify_client=client))
    queue = InMemoryQueue()
    service = IngestionService(
        session_factory=session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(service.process_message)

    run_id = await service.start_run(
        "naukri",
        {"query": "engineer", "location": "Bengaluru", "limit": 5},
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
            select(func.count()).select_from(Job).where(Job.source == "naukri")
        )
        assert count == 2

    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("nk-100", "Platform Engineer"),
            _item(
                "nk-200",
                "Data Engineer",
                description={"short": "Pipelines and dbt"},
            ),
        ]
    )
    run_id_2 = await service.start_run("naukri", {"query": "engineer"})
    await queue.drain()
    record_2 = await service.get_run(run_id_2)
    assert record_2 is not None
    assert record_2.status == RunStatus.SUCCEEDED
    assert record_2.jobs_created == 0
    assert record_2.jobs_updated == 1
    assert record_2.jobs_unchanged == 1
