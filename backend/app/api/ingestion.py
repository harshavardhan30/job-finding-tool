"""Ingestion trigger and status endpoints."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.queue.base import IngestionRunRecord

router = APIRouter()


class StartIngestionRequest(BaseModel):
    source: str = Field(..., min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)


class StartIngestionResponse(BaseModel):
    run_id: UUID
    status: str = "queued"


@router.post(
    "/runs",
    response_model=StartIngestionResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_ingestion(
    body: StartIngestionRequest,
    request: Request,
) -> StartIngestionResponse:
    ingestion = request.app.state.ingestion_service
    registry = request.app.state.source_registry

    if not registry.has(body.source):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown job source: {body.source}",
        )

    run_id = await ingestion.start_run(body.source, body.params)
    return StartIngestionResponse(run_id=run_id, status="queued")


@router.get("/runs/{run_id}", response_model=IngestionRunRecord)
async def get_ingestion_run(run_id: UUID, request: Request) -> IngestionRunRecord:
    ingestion = request.app.state.ingestion_service
    record = await ingestion.get_run(run_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ingestion run not found",
        )
    return record


@router.get("/sources")
async def list_sources(request: Request) -> dict[str, list[str]]:
    registry = request.app.state.source_registry
    return {"sources": registry.keys()}
