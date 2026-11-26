"""IndeedJobSource fetch tests with mocked Apify client."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.db.models.job import Job
from app.integrations.apify.client import ApifyError
from app.queue.base import RunStatus
from app.queue.memory import InMemoryQueue
from app.services.ingestion import IngestionService
from app.sources.base import FetchParams
from app.sources.indeed import IndeedJobSource
from app.sources.registry import JobSourceRegistry, build_default_registry


def _item(job_id: str, title: str, **extra):
    data = {
        "id": job_id,
        "title": title,
        "companyDetails": {"name": "Acme", "websiteUrl": "https://acme.example"},
        "formattedLocation": "Remote",
        "viewJobLink": f"/viewjob?jk={job_id}",
        "jobDescription": "Role description",
        "jobTypes": ["Full-time"],
        "pubDate": 1_700_000_000_000,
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

    source = IndeedJobSource(apify_client=client)
    jobs = await source.fetch(FetchParams(query="engineer", limit=10))

    assert len(jobs) == 2
    assert {j.source_job_id for j in jobs} == {"1", "2"}
    assert all(j.source == "indeed" for j in jobs)
    assert all(j.raw_data is not None for j in jobs)
    client.run_actor_and_get_items.assert_awaited_once()
    args = client.run_actor_and_get_items.await_args
    assert args.args[1]["query"] == "engineer"
    assert args.args[1]["count"] == 10


@pytest.mark.asyncio
async def test_fetch_empty_dataset() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(return_value=[])
    client.aclose = AsyncMock()

    source = IndeedJobSource(apify_client=client)
    jobs = await source.fetch()
    assert jobs == []


@pytest.mark.asyncio
async def test_fetch_apify_failure_propagates() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        side_effect=ApifyError("Actor run failed")
    )
    client.aclose = AsyncMock()

    source = IndeedJobSource(apify_client=client)
    with pytest.raises(ApifyError, match="Actor run failed"):
        await source.fetch(FetchParams(query="x"))


def test_indeed_registered_in_default_registry() -> None:
    registry = build_default_registry()
    assert registry.has("indeed")
    assert isinstance(registry.get("indeed"), IndeedJobSource)


@pytest.mark.asyncio
async def test_indeed_ingestion_dedup_pipeline(session_factory) -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("ind-100", "Platform Engineer"),
            _item("ind-100", "Platform Engineer"),
            _item("ind-200", "Data Engineer", jobDescription="Warehouses"),
        ]
    )
    client.aclose = AsyncMock()

    registry = JobSourceRegistry()
    registry.register(IndeedJobSource(apify_client=client))
    queue = InMemoryQueue()
    service = IngestionService(
        session_factory=session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(service.process_message)

    run_id = await service.start_run(
        "indeed",
        {"query": "engineer", "location": "Austin, TX", "limit": 5},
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
            select(func.count()).select_from(Job).where(Job.source == "indeed")
        )
        assert count == 2

    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("ind-100", "Platform Engineer"),
            _item("ind-200", "Data Engineer", jobDescription="Pipelines and dbt"),
        ]
    )
    run_id_2 = await service.start_run("indeed", {"query": "engineer"})
    await queue.drain()
    record_2 = await service.get_run(run_id_2)
    assert record_2 is not None
    assert record_2.status == RunStatus.SUCCEEDED
    assert record_2.jobs_created == 0
    assert record_2.jobs_updated == 1
    assert record_2.jobs_unchanged == 1
