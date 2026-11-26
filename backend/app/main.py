"""FastAPI application factory."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI

from app.api.router import api_router
from app.config import get_settings
from app.db.session import dispose_engine, init_engine
from app.queue.memory import InMemoryQueue
from app.services.discovery import DiscoveryService
from app.services.ingestion import IngestionService
from app.sources.registry import build_default_registry


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    engine = init_engine(settings.database_url)

    from app.db.session import async_session_factory

    assert async_session_factory is not None

    registry = build_default_registry()
    queue = InMemoryQueue()
    ingestion = IngestionService(
        session_factory=async_session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(ingestion.process_message)

    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = async_session_factory
    app.state.source_registry = registry
    app.state.queue = queue
    app.state.ingestion_service = ingestion
    app.state.discovery_service = DiscoveryService(
        session_factory=async_session_factory,
        registry=registry,
        ingestion=ingestion,
        user_email=settings.default_user_email,
    )

    yield

    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(api_router)
    return app


app = create_app()
