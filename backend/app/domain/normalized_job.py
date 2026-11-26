"""Source-agnostic normalized job schema."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NormalizedRequirement(BaseModel):
    """Optional structured requirement extracted by an adapter (never fabricated)."""

    model_config = ConfigDict(extra="forbid")

    requirement_type: str
    value: str
    is_required: bool = True
    metadata: dict[str, Any] | None = None


class NormalizedJob(BaseModel):
    """
    Common job shape produced by every JobSource adapter.

    Missing fields must remain None / empty — never invent data.
    Original source payload belongs in raw_data.
    """

    model_config = ConfigDict(extra="forbid")

    source: str = Field(..., min_length=1, max_length=64)
    source_job_id: str = Field(..., min_length=1, max_length=512)
    title: str = Field(..., min_length=1)
    company: str | None = None
    company_url: str | None = None
    job_url: str | None = None
    description: str | None = None
    location: str | None = None
    employment_type: str | None = None
    work_arrangement: str | None = None
    salary: dict[str, Any] | None = None
    experience: dict[str, Any] | list[Any] | None = None
    skills: list[Any] | dict[str, Any] | None = None
    posted_at: datetime | None = None
    raw_data: dict[str, Any] | list[Any] | None = None
    requirements: list[NormalizedRequirement] = Field(default_factory=list)

    @field_validator("source", "source_job_id", "title")
    @classmethod
    def strip_required_strings(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator(
        "company",
        "company_url",
        "job_url",
        "description",
        "location",
        "employment_type",
        "work_arrangement",
    )
    @classmethod
    def strip_optional_strings(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None
