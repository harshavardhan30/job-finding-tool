"""Candidate profile persistence on the existing users / user_profiles tables.

There is no authentication yet, so everything belongs to one local user
(``settings.default_user_email``). Profile fields map onto the existing columns:

- ``skills``       -> ``user_profiles.skills`` (list of strings)
- ``experience``   -> ``user_profiles.experience`` (``{"min_years", "max_years"}``)
- everything else  -> ``user_profiles.preferences`` (JSONB)
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import User
from app.db.models.user_profile import UserProfile

WorkArrangement = Literal["any", "remote", "hybrid", "onsite"]
MAX_LIST_ITEMS = 50


def _clean_list(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        text = " ".join(value.split())
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
    return out


class CandidateProfile(BaseModel):
    target_roles: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    locations: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    skills: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS * 5)
    experience_min_years: int | None = Field(default=None, ge=0, le=60)
    experience_max_years: int | None = Field(default=None, ge=0, le=60)
    min_salary: int | None = Field(default=None, ge=0)
    # ISO code of min_salary (e.g. "INR"); salary is only compared when the codes match.
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    work_arrangement: WorkArrangement = "any"
    education: str | None = Field(default=None, max_length=200)

    @field_validator("target_roles", "locations", "skills")
    @classmethod
    def _normalize_list(cls, value: list[str]) -> list[str]:
        return _clean_list(value)

    @field_validator("salary_currency")
    @classmethod
    def _upper_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else None

    @field_validator("education")
    @classmethod
    def _normalize_education(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return " ".join(value.split()) or None

    @model_validator(mode="after")
    def _check_experience_range(self) -> "CandidateProfile":
        lo, hi = self.experience_min_years, self.experience_max_years
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("experience_min_years cannot exceed experience_max_years")
        return self


class DiscoverySettings(BaseModel):
    """The saved, non-profile part of the discovery configuration."""

    sources: list[str] = Field(default_factory=list)
    limit_per_query: int = Field(default=20, ge=1, le=100)

    @field_validator("sources")
    @classmethod
    def _normalize_sources(cls, value: list[str]) -> list[str]:
        return _clean_list(value)


async def get_or_create_user(session: AsyncSession, email: str) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email)
        session.add(user)
        await session.flush()
    return user


async def _get_or_create_profile(session: AsyncSession, user: User) -> UserProfile:
    profile = await session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    if profile is None:
        profile = UserProfile(user_id=user.id)
        session.add(profile)
        await session.flush()
    return profile


def _prefs(profile: UserProfile) -> dict[str, Any]:
    return dict(profile.preferences or {})


def profile_from_row(row: UserProfile | None) -> CandidateProfile:
    if row is None:
        return CandidateProfile()
    prefs = row.preferences or {}
    experience = row.experience if isinstance(row.experience, dict) else {}
    skills = row.skills if isinstance(row.skills, list) else []
    return CandidateProfile(
        target_roles=prefs.get("target_roles") or [],
        locations=prefs.get("locations") or [],
        skills=[s for s in skills if isinstance(s, str)],
        experience_min_years=experience.get("min_years"),
        experience_max_years=experience.get("max_years"),
        min_salary=prefs.get("min_salary"),
        salary_currency=prefs.get("salary_currency"),
        work_arrangement=prefs.get("work_arrangement") or "any",
        education=prefs.get("education"),
    )


def discovery_from_row(row: UserProfile | None) -> DiscoverySettings:
    stored = ((row.preferences or {}) if row else {}).get("discovery") or {}
    return DiscoverySettings.model_validate(stored)


async def load_profile(
    session: AsyncSession, user: User
) -> tuple[CandidateProfile, DiscoverySettings]:
    row = await session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    return profile_from_row(row), discovery_from_row(row)


async def save_profile(
    session: AsyncSession, user: User, profile: CandidateProfile
) -> CandidateProfile:
    row = await _get_or_create_profile(session, user)
    prefs = _prefs(row)  # keeps the saved discovery settings
    prefs.update(
        target_roles=profile.target_roles,
        locations=profile.locations,
        min_salary=profile.min_salary,
        salary_currency=profile.salary_currency,
        work_arrangement=profile.work_arrangement,
        education=profile.education,
    )
    row.skills = profile.skills
    row.experience = {
        "min_years": profile.experience_min_years,
        "max_years": profile.experience_max_years,
    }
    row.preferences = prefs
    await session.flush()
    return profile_from_row(row)


async def save_discovery_settings(
    session: AsyncSession, user: User, settings: DiscoverySettings
) -> DiscoverySettings:
    row = await _get_or_create_profile(session, user)
    prefs = _prefs(row)
    prefs["discovery"] = settings.model_dump()
    row.preferences = prefs
    await session.flush()
    return discovery_from_row(row)
