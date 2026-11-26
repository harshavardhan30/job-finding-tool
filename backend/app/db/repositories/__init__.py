"""Data access repositories."""

from app.db.repositories.jobs import JobRepository
from app.db.repositories.job_sources import JobSourceRepository

__all__ = ["JobRepository", "JobSourceRepository"]
