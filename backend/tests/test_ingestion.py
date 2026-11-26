"""Ingestion service and API tests."""

import asyncio

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.db.models.job import Job
from app.queue.base import RunStatus
from app.services.ingestion import IngestionService
from app.sources.registry import build_default_registry
from app.queue.memory import InMemoryQueue


@pytest.mark.asyncio
async def test_ingestion_service_persists_fake_jobs(session_factory) -> None:
    registry = build_default_registry()
    queue = InMemoryQueue()
    service = IngestionService(
        session_factory=session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(service.process_message)

    run_id = await service.start_run("fake", {})
    await queue.drain()

    record = await service.get_run(run_id)
    assert record is not None
    assert record.status == RunStatus.SUCCEEDED
    assert record.jobs_fetched == 3
    assert record.jobs_created == 3

    async with session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(Job))
        assert count == 3

    # Second run should be unchanged
    run_id_2 = await service.start_run("fake", {})
    await queue.drain()
    record_2 = await service.get_run(run_id_2)
    assert record_2 is not None
    assert record_2.status == RunStatus.SUCCEEDED
    assert record_2.jobs_created == 0
    assert record_2.jobs_unchanged == 3


@pytest.mark.asyncio
async def test_ingestion_api_async_flow(client: AsyncClient, app, session_factory) -> None:
    response = await client.post(
        "/api/v1/ingestion/runs",
        json={"source": "fake", "params": {"limit": 2}},
    )
    assert response.status_code == 202
    run_id = response.json()["run_id"]

    queue: InMemoryQueue = app.state.queue
    await queue.drain()

    # Allow status propagation
    for _ in range(20):
        status_resp = await client.get(f"/api/v1/ingestion/runs/{run_id}")
        assert status_resp.status_code == 200
        body = status_resp.json()
        if body["status"] in {RunStatus.SUCCEEDED, RunStatus.FAILED}:
            break
        await asyncio.sleep(0.05)

    assert body["status"] == RunStatus.SUCCEEDED
    assert body["jobs_fetched"] == 2
    assert body["jobs_created"] == 2

    async with session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(Job))
        assert count == 2


@pytest.mark.asyncio
async def test_ingestion_unknown_source(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/ingestion/runs",
        json={"source": "ycombinator", "params": {}},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_list_sources(client: AsyncClient) -> None:
    response = await client.get("/api/v1/ingestion/sources")
    assert response.status_code == 200
    sources = response.json()["sources"]
    assert "fake" in sources
    assert "linkedin" in sources
    assert "indeed" in sources
    assert "naukri" in sources
    assert "wellfound" in sources
    assert "yc" in sources
    assert "career_site" in sources
