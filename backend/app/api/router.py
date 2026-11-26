"""Aggregate API router."""

from fastapi import APIRouter

from app.api import discovery, health, ingestion, jobs, profile, recommendations

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(ingestion.router, prefix="/api/v1/ingestion", tags=["ingestion"])
api_router.include_router(jobs.router, prefix="/api/v1/jobs", tags=["jobs"])
api_router.include_router(profile.router, prefix="/api/v1/profile", tags=["profile"])
api_router.include_router(discovery.router, prefix="/api/v1/discovery", tags=["discovery"])
api_router.include_router(
    recommendations.router, prefix="/api/v1/recommendations", tags=["recommendations"]
)
