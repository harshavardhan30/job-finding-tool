"""Ranked job recommendations for the saved profile."""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.services.profiles import get_or_create_user, load_profile
from app.services.recommendations import RecommendationsResponse, SortOrder, recommend

router = APIRouter()


@router.get("", response_model=RecommendationsResponse)
async def get_recommendations(
    request: Request,
    min_score: Annotated[int, Query(ge=0, le=100)] = 0,
    sort: SortOrder = SortOrder.SCORE,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RecommendationsResponse:
    async with request.app.state.session_factory() as session:
        user = await get_or_create_user(session, request.app.state.settings.default_user_email)
        profile, _ = await load_profile(session, user)
        await session.commit()
        return await recommend(
            session, profile, min_score=min_score, sort=sort, limit=limit, offset=offset
        )
