"""Recommendations endpoint: ranking, filtering, paging, requirement persistence."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db.models.job_structured_requirements import JobStructuredRequirements
from app.domain.normalized_job import NormalizedJob
from app.domain.requirements import EXTRACTOR_VERSION
from app.services.deduplication import DeduplicationService

T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)

PROFILE = {
    "target_roles": ["Python Developer"],
    "locations": ["Bengaluru"],
    "skills": ["Python", "FastAPI", "PostgreSQL"],
    "experience_min_years": 2,
    "experience_max_years": 5,
    "min_salary": 1500000,
    "salary_currency": "INR",
    "work_arrangement": "hybrid",
    "education": "B.Tech",
}

DESCRIPTION = (
    "Requirements:\n- 3+ years of experience with Python and FastAPI\n- PostgreSQL\n"
    "Nice to have:\n- Kafka\n"
)


def job(source_job_id: str, **kw) -> NormalizedJob:
    base = dict(
        source="linkedin",
        source_job_id=source_job_id,
        title="Python Developer",
        company=f"Co {source_job_id}",
        location="Bengaluru, Karnataka, India",
        job_url=f"https://example.com/{source_job_id}",
        raw_data={"id": source_job_id},
        posted_at=T0,
    )
    base.update(kw)
    return NormalizedJob(**base)


async def seed(session_factory, jobs: list[NormalizedJob]) -> None:
    async with session_factory() as session:
        dedup = DeduplicationService(session)
        for i, j in enumerate(jobs):
            await dedup.upsert(j, source_id=None, seen_at=T0 + timedelta(minutes=i))
        await session.commit()


@pytest.fixture
async def seeded(session_factory):
    await seed(
        session_factory,
        [
            job("strong", description=DESCRIPTION, work_arrangement="hybrid", posted_at=T0),
            job(
                "weak",
                title="Principal Java Architect",
                company="Globex",
                location="Pune, India",
                skills=["Java", "Spring Boot", "Kafka"],
                experience={"years_min": 12},
                work_arrangement="onsite",
                posted_at=T0 + timedelta(days=3),
            ),
            job("sparse", title="Python Developer", company="Initech", location=None, posted_at=None),
            # Same company/title/location on another source -> hidden duplicate.
            job("dup", source="indeed", description=DESCRIPTION, company="Co strong", posted_at=T0),
        ],
    )


async def put_profile(client: AsyncClient, profile=PROFILE) -> None:
    assert (await client.put("/api/v1/profile", json=profile)).status_code == 200


async def rec(client: AsyncClient, **params):
    response = await client.get("/api/v1/recommendations", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(body) -> list[str]:
    return [i["job_url"].rsplit("/", 1)[1] for i in body["items"]]


@pytest.mark.asyncio
async def test_empty_profile_returns_nothing_with_flag(client, seeded) -> None:
    body = await rec(client)
    assert body["profile_empty"] is True and body["items"] == [] and body["total"] == 0


@pytest.mark.asyncio
async def test_ranks_strong_above_sparse_above_weak(client, seeded) -> None:
    await put_profile(client)
    body = await rec(client)
    assert ids(body) == ["strong", "sparse", "weak"]  # duplicate hidden
    assert body["total"] == 3 and body["profile_empty"] is False
    scores = [i["match"]["score"] for i in body["items"]]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] >= 80 and scores[-1] < 40


@pytest.mark.asyncio
async def test_item_contents(client, seeded) -> None:
    await put_profile(client)
    strong, sparse, weak = (await rec(client))["items"]

    assert strong["title"] == "Python Developer" and strong["company"] == "Co strong"
    m = strong["match"]
    assert m["label"] == "strong"
    assert m["matched_skills"] == ["Python", "FastAPI", "PostgreSQL"]
    assert m["missing_skills"] == [] and m["missing_preferred_skills"] == ["Kafka"]
    assert "3+ years of experience" in strong["important_requirements"]
    assert m["explanation"].startswith("Strong match")
    assert strong["work_arrangement"] == "hybrid"

    # Missing data: unknown components are null and never produce blockers or missing skills.
    s = sparse["match"]
    assert s["components"]["location"]["score"] is None
    assert s["components"]["experience"]["score"] is None
    assert s["components"]["salary"]["score"] is None
    assert s["matched_skills"] == ["Python"]  # only what the title itself states
    assert s["blockers"] == [] and s["missing_skills"] == []

    w = weak["match"]
    assert w["label"] == "weak" and w["matched_skills"] == []
    assert w["missing_skills"] == ["Java", "Spring Boot", "Kafka"]
    assert any("12+" in b for b in w["blockers"])
    assert any("Pune" in b for b in w["blockers"])


@pytest.mark.asyncio
async def test_min_score_filters_and_total_reflects_it(client, seeded) -> None:
    await put_profile(client)
    body = await rec(client, min_score=60)
    assert ids(body) == ["strong", "sparse"] and body["total"] == 2
    assert (await rec(client, min_score=100))["total"] == 0


@pytest.mark.asyncio
async def test_pagination(client, seeded) -> None:
    await put_profile(client)
    first = await rec(client, limit=2)
    second = await rec(client, limit=2, offset=2)
    assert ids(first) == ["strong", "sparse"] and ids(second) == ["weak"]
    assert first["total"] == second["total"] == 3
    assert (first["limit"], second["offset"]) == (2, 2)
    assert (await rec(client, limit=2, offset=10))["items"] == []


@pytest.mark.asyncio
async def test_sort_newest_orders_by_posted_date(client, seeded) -> None:
    await put_profile(client)
    # weak posted +3 days, strong at T0, sparse has no posted_at (sorts last).
    assert ids(await rec(client, sort="newest")) == ["weak", "strong", "sparse"]
    assert ids(await rec(client, sort="score")) == ["strong", "sparse", "weak"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params",
    [{"min_score": 101}, {"min_score": -1}, {"limit": 0}, {"limit": 101}, {"offset": -1}, {"sort": "best"}],
)
async def test_invalid_query_params_rejected(client, params) -> None:
    assert (await client.get("/api/v1/recommendations", params=params)).status_code == 422


@pytest.mark.asyncio
async def test_requirements_are_persisted_once_and_reused(client, seeded, session_factory) -> None:
    await put_profile(client)
    await rec(client)
    async with session_factory() as session:
        rows = (await session.scalars(select(JobStructuredRequirements))).all()
        assert len(rows) == 3  # duplicate row is not scored, so not extracted
        stamped = {r.job_id: r.extracted_at for r in rows}
        strong = next(r for r in rows if "Kafka" in r.data["preferred_skills"])
        assert strong.extractor_version == EXTRACTOR_VERSION
        assert strong.data["experience_years_min"] == 3
    await rec(client)
    async with session_factory() as session:
        again = {r.job_id: r.extracted_at for r in (await session.scalars(select(JobStructuredRequirements))).all()}
    assert again == stamped  # nothing re-extracted


@pytest.mark.asyncio
async def test_changed_job_is_re_extracted(client, seeded, session_factory) -> None:
    await put_profile(client)
    await rec(client)
    # The source re-posts the job with a different description (new content hash).
    await seed(session_factory, [job("strong", description="Requirements:\n- Rust\n- Terraform\n")])
    body = await rec(client)
    strong = next(i for i in body["items"] if i["job_url"].endswith("/strong"))
    assert strong["match"]["missing_skills"] == ["Rust", "Terraform"]


@pytest.mark.asyncio
async def test_stale_extractor_version_is_re_extracted(client, seeded, session_factory) -> None:
    await put_profile(client)
    await rec(client)
    async with session_factory() as session:
        for row in (await session.scalars(select(JobStructuredRequirements))).all():
            row.extractor_version = EXTRACTOR_VERSION - 1
            row.data = {}
        await session.commit()
    assert ids(await rec(client)) == ["strong", "sparse", "weak"]
    async with session_factory() as session:
        versions = {r.extractor_version for r in (await session.scalars(select(JobStructuredRequirements))).all()}
    assert versions == {EXTRACTOR_VERSION}


@pytest.mark.asyncio
async def test_skills_only_profile_still_ranks(client, seeded) -> None:
    await put_profile(client, {"skills": ["Java", "Spring Boot"]})
    body = await rec(client)
    assert body["profile_empty"] is False
    assert ids(body)[0] == "weak"  # the only job that lists those skills
