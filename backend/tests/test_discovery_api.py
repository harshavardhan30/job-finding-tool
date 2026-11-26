"""Candidate profile + discovery API tests (stub sources, real DB, real ingestion/dedup)."""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.router import api_router
from app.config import get_settings
from app.db.models.job import Job
from app.domain.normalized_job import NormalizedJob
from app.queue.memory import InMemoryQueue
from app.services.discovery import MAX_QUERIES_PER_SOURCE, DiscoveryService
from app.services.ingestion import IngestionService
from app.sources.base import FetchParams, JobSource
from app.sources.registry import JobSourceRegistry


class StubSource(JobSource):
    """Returns one job per (query, location); records every FetchParams it receives."""

    def __init__(self, key: str, *, fail: bool = False, delay: float = 0.0) -> None:
        self.key = key
        self.display_name = f"Stub {key}"
        self.calls: list[FetchParams] = []
        self._fail = fail
        self._delay = delay

    async def fetch(self, params: FetchParams | None = None) -> list[NormalizedJob]:
        params = params or FetchParams()
        self.calls.append(params)
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._fail:
            raise RuntimeError("upstream exploded")
        slug = f"{params.query}-{params.location}".lower().replace(" ", "-")
        return [
            NormalizedJob(
                source=self.key,
                source_job_id=f"{self.key}-{slug}",
                title=params.query or "Engineer",
                company=f"Co {slug}",
                location=params.location,
                job_url=f"https://{self.key}.example/{slug}",
                raw_data={"slug": slug},
            )
        ]


@pytest.fixture
def stubs() -> dict[str, StubSource]:
    return {"linkedin": StubSource("linkedin"), "yc": StubSource("yc"), "naukri": StubSource("naukri")}


@pytest_asyncio.fixture
async def stub_app(session_factory, stubs):
    registry = JobSourceRegistry()
    registry.register(StubSource("fake"))
    for source in stubs.values():
        registry.register(source)

    queue = InMemoryQueue()
    ingestion = IngestionService(session_factory=session_factory, registry=registry, queue=queue)
    queue.set_handler(ingestion.process_message)
    settings = get_settings()

    app = FastAPI()
    app.include_router(api_router)
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.source_registry = registry
    app.state.ingestion_service = ingestion
    app.state.discovery_service = DiscoveryService(
        session_factory=session_factory,
        registry=registry,
        ingestion=ingestion,
        user_email=settings.default_user_email,
    )
    return app


@pytest_asyncio.fixture
async def api(stub_app):
    async with AsyncClient(transport=ASGITransport(app=stub_app), base_url="http://test") as ac:
        yield ac


PROFILE = {
    "target_roles": ["Backend Engineer", "Data Engineer"],
    "locations": ["Bengaluru"],
    "skills": ["Python", "SQL"],
    "experience_min_years": 2,
    "experience_max_years": 5,
    "min_salary": 1500000,
    "salary_currency": "INR",
    "work_arrangement": "hybrid",
    "education": "B.Tech Computer Science",
}


# --- profile -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_empty_profile_defaults(api) -> None:
    body = (await api.get("/api/v1/profile")).json()
    assert body["target_roles"] == []
    assert body["work_arrangement"] == "any"
    assert body["experience_min_years"] is None


@pytest.mark.asyncio
async def test_profile_round_trip_persists(api, session_factory) -> None:
    response = await api.put("/api/v1/profile", json=PROFILE)
    assert response.status_code == 200
    assert (await api.get("/api/v1/profile")).json() == PROFILE

    # Stored on the existing user / user_profiles tables, one row each.
    from app.db.models.user import User
    from app.db.models.user_profile import UserProfile

    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(User)) == 1
        row = (await session.scalars(select(UserProfile))).one()
        assert row.skills == ["Python", "SQL"]
        assert row.experience == {"min_years": 2, "max_years": 5}
        assert row.preferences["target_roles"] == PROFILE["target_roles"]

    await api.put("/api/v1/profile", json={**PROFILE, "target_roles": ["SRE"]})
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(UserProfile)) == 1


@pytest.mark.asyncio
async def test_profile_lists_are_cleaned(api) -> None:
    body = (
        await api.put(
            "/api/v1/profile",
            json={"target_roles": ["  Backend   Engineer ", "backend engineer", ""], "skills": []},
        )
    ).json()
    assert body["target_roles"] == ["Backend Engineer"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "patch",
    [
        {"experience_min_years": 8, "experience_max_years": 2},
        {"min_salary": -1},
        {"work_arrangement": "teleport"},
        {"experience_min_years": -1},
    ],
)
async def test_invalid_profile_rejected(api, patch) -> None:
    assert (await api.put("/api/v1/profile", json={**PROFILE, **patch})).status_code == 422


# --- discovery config --------------------------------------------------------


@pytest.mark.asyncio
async def test_config_defaults_to_all_real_sources_excluding_fake(api) -> None:
    body = (await api.get("/api/v1/discovery/config")).json()
    assert body["available_sources"] == ["linkedin", "naukri", "yc"]
    assert body["config"]["sources"] == ["linkedin", "naukri", "yc"]
    assert body["config"]["limit_per_query"] == 20


@pytest.mark.asyncio
async def test_config_combines_profile_and_saved_sources(api) -> None:
    await api.put("/api/v1/profile", json=PROFILE)
    saved = await api.put(
        "/api/v1/discovery/config", json={"sources": ["yc", "linkedin"], "limit_per_query": 5}
    )
    config = saved.json()["config"]
    assert config["roles"] == PROFILE["target_roles"]
    assert config["locations"] == ["Bengaluru"]
    assert (config["experience_min_years"], config["experience_max_years"]) == (2, 5)
    assert config["sources"] == ["yc", "linkedin"]
    assert config["limit_per_query"] == 5

    # Saving the profile again must not wipe the discovery settings.
    await api.put("/api/v1/profile", json={**PROFILE, "skills": ["Go"]})
    assert (await api.get("/api/v1/discovery/config")).json()["config"]["sources"] == [
        "yc",
        "linkedin",
    ]


@pytest.mark.asyncio
async def test_config_rejects_unknown_and_fixture_sources(api) -> None:
    for bad in (["nope"], ["fake"]):
        response = await api.put("/api/v1/discovery/config", json={"sources": bad})
        assert response.status_code == 422


# --- discovery run -----------------------------------------------------------


@pytest.mark.asyncio
async def test_run_requires_target_roles(api) -> None:
    response = await api.post("/api/v1/discovery/run")
    assert response.status_code == 422
    assert "target role" in response.json()["detail"]
    assert (await api.get("/api/v1/discovery/runs/latest")).json() is None


@pytest.mark.asyncio
async def test_run_fetches_each_selected_source_with_profile_filters(
    api, stubs, session_factory
) -> None:
    await api.put("/api/v1/profile", json=PROFILE)
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin", "yc"], "limit_per_query": 7})

    response = await api.post("/api/v1/discovery/run")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["status"] == "succeeded"
    assert [r["source"] for r in body["results"]] == ["linkedin", "yc"]
    assert (body["total_fetched"], body["total_created"], body["total_unchanged"]) == (4, 4, 0)
    for result in body["results"]:
        assert (result["queries"], result["fetched"], result["created"]) == (2, 2, 2)
        assert result["errors"] == []

    # Roles x locations, limit applied, unselected source untouched.
    assert [(c.query, c.location, c.limit) for c in stubs["linkedin"].calls] == [
        ("Backend Engineer", "Bengaluru", 7),
        ("Data Engineer", "Bengaluru", 7),
    ]
    assert stubs["naukri"].calls == []

    # Jobs really went through the ingestion/dedup pipeline into the jobs table.
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 4


@pytest.mark.asyncio
async def test_second_run_reports_unchanged_not_created(api, session_factory) -> None:
    await api.put("/api/v1/profile", json=PROFILE)
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin"]})
    await api.post("/api/v1/discovery/run")
    body = (await api.post("/api/v1/discovery/run")).json()

    assert (body["total_fetched"], body["total_created"], body["total_unchanged"]) == (2, 0, 2)
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Job)) == 2


@pytest.mark.asyncio
async def test_cross_source_duplicates_are_linked_by_existing_dedup(
    api, stubs, session_factory
) -> None:
    def same_job(source: str, job_id: str):
        async def fetch(params=None):
            return [
                NormalizedJob(
                    source=source,
                    source_job_id=job_id,
                    title="Backend Engineer",
                    company="Acme",
                    location="Bengaluru",
                    raw_data={},
                )
            ]

        return fetch

    stubs["linkedin"].fetch = same_job("linkedin", "a")  # type: ignore[method-assign]
    stubs["yc"].fetch = same_job("yc", "b")  # type: ignore[method-assign]

    await api.put("/api/v1/profile", json={**PROFILE, "target_roles": ["Backend Engineer"]})
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin"]})
    await api.post("/api/v1/discovery/run")
    await api.put("/api/v1/discovery/config", json={"sources": ["yc"]})
    await api.post("/api/v1/discovery/run")

    async with session_factory() as session:
        jobs = (await session.scalars(select(Job))).all()
    assert len(jobs) == 2
    # Discovery never bypasses dedup: exactly one row is canonical, the other points at it.
    assert sorted(j.canonical_job_id is None for j in jobs) == [False, True]


@pytest.mark.asyncio
async def test_failing_source_is_reported_without_sinking_the_run(api, stubs) -> None:
    stubs["yc"]._fail = True
    await api.put("/api/v1/profile", json=PROFILE)
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin", "yc"]})

    body = (await api.post("/api/v1/discovery/run")).json()
    by_source = {r["source"]: r for r in body["results"]}

    assert body["status"] == "partial"
    assert by_source["linkedin"]["errors"] == []
    assert by_source["linkedin"]["created"] == 2
    assert by_source["yc"]["fetched"] == 0
    assert len(by_source["yc"]["errors"]) == 2
    assert "upstream exploded" in by_source["yc"]["errors"][0]


@pytest.mark.asyncio
async def test_all_sources_failing_marks_run_failed(api, stubs) -> None:
    for s in stubs.values():
        s._fail = True
    await api.put("/api/v1/profile", json=PROFILE)
    body = (await api.post("/api/v1/discovery/run")).json()
    assert body["status"] == "failed"
    assert body["total_fetched"] == 0


@pytest.mark.asyncio
async def test_query_fanout_is_capped(api, stubs) -> None:
    profile = {
        **PROFILE,
        "target_roles": [f"Role {i}" for i in range(4)],
        "locations": [f"City {i}" for i in range(4)],
    }
    await api.put("/api/v1/profile", json=profile)
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin"]})
    result = (await api.post("/api/v1/discovery/run")).json()["results"][0]
    assert result["queries"] == MAX_QUERIES_PER_SOURCE
    assert result["queries_skipped"] == 16 - MAX_QUERIES_PER_SOURCE


@pytest.mark.asyncio
async def test_no_locations_runs_role_only_queries(api, stubs) -> None:
    await api.put("/api/v1/profile", json={**PROFILE, "locations": []})
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin"]})
    await api.post("/api/v1/discovery/run")
    assert [c.location for c in stubs["linkedin"].calls] == [None, None]


@pytest.mark.asyncio
async def test_latest_run_is_persisted_and_returned(api) -> None:
    await api.put("/api/v1/profile", json=PROFILE)
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin"]})
    ran = (await api.post("/api/v1/discovery/run")).json()

    latest = (await api.get("/api/v1/discovery/runs/latest")).json()
    assert latest["id"] == ran["id"]
    assert latest["results"][0]["source"] == "linkedin"
    assert latest["finished_at"]

    second = (await api.post("/api/v1/discovery/run")).json()
    assert (await api.get("/api/v1/discovery/runs/latest")).json()["id"] == second["id"]


@pytest.mark.asyncio
async def test_concurrent_run_is_rejected(api, stubs) -> None:
    stubs["linkedin"]._delay = 0.3
    await api.put("/api/v1/profile", json=PROFILE)
    await api.put("/api/v1/discovery/config", json={"sources": ["linkedin"]})

    first, second = await asyncio.gather(
        api.post("/api/v1/discovery/run"), _later(api.post("/api/v1/discovery/run"))
    )
    assert sorted([first.status_code, second.status_code]) == [200, 409]


async def _later(coro):
    await asyncio.sleep(0.05)
    return await coro


@pytest.mark.asyncio
async def test_source_concurrency_is_bounded(api, stubs, stub_app) -> None:
    from app.services import discovery as discovery_module

    active = peak = 0

    for key, stub in stubs.items():
        original = stub.fetch

        async def tracked(params=None, _orig=original):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.05)
            try:
                return await _orig(params)
            finally:
                active -= 1

        stub.fetch = tracked  # type: ignore[method-assign]

    discovery_module.MAX_CONCURRENT_SOURCES = 1
    try:
        await api.put("/api/v1/profile", json=PROFILE)
        body = (await api.post("/api/v1/discovery/run")).json()
    finally:
        discovery_module.MAX_CONCURRENT_SOURCES = 3
    assert body["status"] == "succeeded"
    assert peak == 1
