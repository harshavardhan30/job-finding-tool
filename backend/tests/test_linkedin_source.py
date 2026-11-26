"""LinkedInJobSource fetch tests with mocked Apify client."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.db.models.job import Job
from app.integrations.apify.client import ApifyError
from app.queue.base import RunStatus
from app.queue.memory import InMemoryQueue
from app.services.ingestion import IngestionService
from app.sources.base import FetchParams
from app.sources.linkedin import LinkedInJobSource
from app.sources.registry import JobSourceRegistry


def _item(job_id: str, title: str, **extra):
    data = {
        "id": job_id,
        "title": title,
        "companyName": "Acme",
        "location": "Remote",
        "url": f"https://www.linkedin.com/jobs/view/{job_id}",
        "description": "Role description",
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

    source = LinkedInJobSource(apify_client=client)
    jobs = await source.fetch(FetchParams(query="engineer", limit=10))

    assert len(jobs) == 2
    assert {j.source_job_id for j in jobs} == {"1", "2"}
    assert all(j.source == "linkedin" for j in jobs)
    assert all(j.raw_data is not None for j in jobs)
    client.run_actor_and_get_items.assert_awaited_once()


@pytest.mark.asyncio
async def test_fetch_empty_dataset() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(return_value=[])
    client.aclose = AsyncMock()

    source = LinkedInJobSource(apify_client=client)
    jobs = await source.fetch()
    assert jobs == []


@pytest.mark.asyncio
async def test_fetch_apify_failure_propagates() -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        side_effect=ApifyError("Actor run failed")
    )
    client.aclose = AsyncMock()

    source = LinkedInJobSource(apify_client=client)
    with pytest.raises(ApifyError, match="Actor run failed"):
        await source.fetch(FetchParams(query="x"))


@pytest.mark.asyncio
async def test_linkedin_registered_in_default_registry() -> None:
    from app.sources.registry import build_default_registry

    registry = build_default_registry()
    assert registry.has("linkedin")
    assert isinstance(registry.get("linkedin"), LinkedInJobSource)


@pytest.mark.asyncio
async def test_linkedin_ingestion_dedup_pipeline(session_factory) -> None:
    client = AsyncMock()
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("li-100", "Platform Engineer"),
            _item("li-100", "Platform Engineer"),  # same identity in one dataset
            _item("li-200", "Data Engineer", description="Updated once"),
        ]
    )
    client.aclose = AsyncMock()

    registry = JobSourceRegistry()
    registry.register(LinkedInJobSource(apify_client=client))
    queue = InMemoryQueue()
    service = IngestionService(
        session_factory=session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(service.process_message)

    run_id = await service.start_run(
        "linkedin",
        {"query": "engineer", "location": "Remote", "limit": 5},
    )
    await queue.drain()

    record = await service.get_run(run_id)
    assert record is not None
    assert record.status == RunStatus.SUCCEEDED
    # 3 mapped items; dedup keeps 2 identities (li-100 created then unchanged, li-200 created)
    assert record.jobs_fetched == 3
    assert record.jobs_created == 2
    assert record.jobs_unchanged == 1

    async with session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(Job))
        assert count == 2

        result = await session.execute(
            select(Job).where(Job.source == "linkedin", Job.source_job_id == "li-100")
        )
        job = result.scalar_one()
        assert job.title == "Platform Engineer"
        assert job.raw_data["id"] == "li-100"

    # Second run: content change on li-200
    client.run_actor_and_get_items = AsyncMock(
        return_value=[
            _item("li-100", "Platform Engineer"),
            _item("li-200", "Data Engineer", description="Pipelines and dbt"),
        ]
    )
    run_id_2 = await service.start_run("linkedin", {"query": "engineer"})
    await queue.drain()
    record_2 = await service.get_run(run_id_2)
    assert record_2 is not None
    assert record_2.status == RunStatus.SUCCEEDED
    assert record_2.jobs_created == 0
    assert record_2.jobs_updated == 1
    assert record_2.jobs_unchanged == 1
