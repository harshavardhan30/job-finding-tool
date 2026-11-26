"""Shared pytest fixtures."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.router import api_router
from app.config import get_settings
from app.db.base import Base
from app.db import models  # noqa: F401 — register metadata
from app.queue.memory import InMemoryQueue
from app.services.ingestion import IngestionService
from app.sources.registry import build_default_registry


def test_database_url() -> str:
    """Tests TRUNCATE their tables, so they never run against the dev database."""
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    url = make_url(get_settings().database_url)
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine(test_database_url(), pool_pre_ping=True)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE applications, job_requirements, job_structured_requirements, jobs, job_sources, "
                "user_profiles, discovery_runs, users RESTART IDENTITY CASCADE"
            )
        )
    yield factory


@pytest_asyncio.fixture
async def db_session(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def app(session_factory):
    application = FastAPI(title="test")
    application.include_router(api_router)

    registry = build_default_registry()
    queue = InMemoryQueue()
    ingestion = IngestionService(
        session_factory=session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(ingestion.process_message)

    application.state.settings = get_settings()
    application.state.session_factory = session_factory
    application.state.source_registry = registry
    application.state.queue = queue
    application.state.ingestion_service = ingestion
    return application


@pytest_asyncio.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
