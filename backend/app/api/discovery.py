"""Job discovery endpoints."""

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.services.discovery import (
    DiscoveryBusyError,
    DiscoveryConfig,
    DiscoveryError,
    DiscoveryRunResult,
    DiscoveryService,
)
from app.services.profiles import (
    DiscoverySettings,
    get_or_create_user,
    save_discovery_settings,
)

router = APIRouter()


class DiscoveryConfigResponse(BaseModel):
    config: DiscoveryConfig
    available_sources: list[str]


def _service(request: Request) -> DiscoveryService:
    return request.app.state.discovery_service


async def _config_response(request: Request) -> DiscoveryConfigResponse:
    service = _service(request)
    async with request.app.state.session_factory() as session:
        config = await service.load_config(session)
        await session.commit()
    return DiscoveryConfigResponse(config=config, available_sources=service.available_sources())


@router.get("/config", response_model=DiscoveryConfigResponse)
async def get_config(request: Request) -> DiscoveryConfigResponse:
    return await _config_response(request)


@router.put("/config", response_model=DiscoveryConfigResponse)
async def put_config(body: DiscoverySettings, request: Request) -> DiscoveryConfigResponse:
    service = _service(request)
    unknown = [s for s in body.sources if s not in service.available_sources()]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown discovery source(s): {', '.join(unknown)}",
        )
    async with request.app.state.session_factory() as session:
        user = await get_or_create_user(session, request.app.state.settings.default_user_email)
        await save_discovery_settings(session, user, body)
        await session.commit()
    return await _config_response(request)


@router.post("/run", response_model=DiscoveryRunResult)
async def run_discovery(request: Request) -> DiscoveryRunResult:
    try:
        return await _service(request).run()
    except DiscoveryBusyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except DiscoveryError as exc:
        raise HTTPException(
            status_code=422, detail=str(exc)
        ) from exc


@router.get("/runs/latest", response_model=DiscoveryRunResult | None)
async def latest_run(request: Request) -> DiscoveryRunResult | None:
    async with request.app.state.session_factory() as session:
        return await _service(request).last_run(session)
