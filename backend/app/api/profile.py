"""Candidate profile endpoints."""

from fastapi import APIRouter, Request

from app.services.profiles import (
    CandidateProfile,
    get_or_create_user,
    load_profile,
    save_profile,
)

router = APIRouter()


@router.get("", response_model=CandidateProfile)
async def get_profile(request: Request) -> CandidateProfile:
    async with request.app.state.session_factory() as session:
        user = await get_or_create_user(session, request.app.state.settings.default_user_email)
        profile, _ = await load_profile(session, user)
        await session.commit()
        return profile


@router.put("", response_model=CandidateProfile)
async def put_profile(body: CandidateProfile, request: Request) -> CandidateProfile:
    async with request.app.state.session_factory() as session:
        user = await get_or_create_user(session, request.app.state.settings.default_user_email)
        saved = await save_profile(session, user, body)
        await session.commit()
        return saved
