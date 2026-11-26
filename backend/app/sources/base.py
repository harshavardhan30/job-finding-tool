"""Job source adapter interface."""

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.normalized_job import NormalizedJob


class FetchParams(BaseModel):
    """Generic fetch parameters passed to a source adapter."""

    model_config = ConfigDict(extra="allow")

    query: str | None = None
    location: str | None = None
    limit: int | None = Field(default=None, ge=1, le=1000)
    extra: dict[str, Any] = Field(default_factory=dict)


class JobSource(ABC):
    """
    Every job acquisition channel implements this interface.

    Adapters may call Apify (or other APIs) but must return NormalizedJob
    and preserve original payloads in raw_data without fabricating fields.
    """

    key: str
    display_name: str

    @abstractmethod
    async def fetch(self, params: FetchParams | None = None) -> list[NormalizedJob]:
        """Acquire and normalize jobs for the given parameters."""

    async def healthcheck(self) -> bool:
        """Optional adapter liveness check. Defaults to True."""
        return True
