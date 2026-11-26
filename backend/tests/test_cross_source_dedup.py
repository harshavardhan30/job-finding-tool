"""Cross-source dedup tests against PostgreSQL."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.db.models.job import Job
from app.db.repositories.job_sources import JobSourceRepository
from app.domain.normalized_job import NormalizedJob
from app.queue.memory import InMemoryQueue
from app.services.deduplication import DeduplicationService, MatchRule, UpsertAction
from app.services.ingestion import IngestionService
from app.sources.career_site import CareerSiteJobSource
from app.sources.registry import JobSourceRegistry
from app.sources.yc import YCJobSource

T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _job(source: str, source_job_id: str, **overrides) -> NormalizedJob:
    base = {
        "source": source,
        "source_job_id": source_job_id,
        "title": "Senior Software Engineer",
        "company": "Acme",
        "location": "San Francisco, CA",
        "job_url": f"https://{source}.example/jobs/{source_job_id}",
        "description": f"{source} copy",
        "raw_data": {"from": source, "id": source_job_id},
    }
    base.update(overrides)
    return NormalizedJob(**base)


async def _upsert(dedup: DeduplicationService, job: NormalizedJob, minutes: int = 0):
    return await dedup.upsert(job, source_id=None, seen_at=T0 + timedelta(minutes=minutes))


async def _jobs(session) -> list[Job]:
    return list((await session.execute(select(Job))).scalars().all())


# ------------------------------------------------------------------ rule 1: URL


@pytest.mark.asyncio
async def test_exact_duplicate_by_url_is_linked_and_both_rows_kept(db_session) -> None:
    dedup = DeduplicationService(db_session)
    url = "https://boards.greenhouse.io/acme/jobs/123"
    first = await _upsert(dedup, _job("linkedin", "li-1", job_url=url))
    # URL is the strongest signal: it links even when the title differs.
    second = await _upsert(
        dedup,
        _job("career_site", "cs-1", job_url=url + "?gh_src=li", title="Platform Eng"),
        1,
    )

    assert first.cross_source_match is None
    assert first.job.canonical_job_id is None
    assert second.action == UpsertAction.CREATED
    assert second.cross_source_match is not None
    assert second.cross_source_match.rule == MatchRule.URL
    assert second.job.canonical_job_id == first.job.id
    assert second.job.dedup_rule == "url"

    rows = await _jobs(db_session)
    assert len(rows) == 2
    assert {r.raw_data["from"] for r in rows} == {"linkedin", "career_site"}


@pytest.mark.asyncio
async def test_linkedin_url_variants_match(db_session) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(
        dedup,
        _job(
            "linkedin",
            "4012345678",
            job_url="https://www.linkedin.com/jobs/view/4012345678",
            title="Engineer",
            company="Foo",
        ),
    )
    other = await _upsert(
        dedup,
        _job(
            "career_site",
            "x",
            job_url="https://in.linkedin.com/jobs/view/eng-at-foo-4012345678?trk=abc",
            title="Different title",
            company="Bar",
            location="Elsewhere",
        ),
        1,
    )
    assert other.cross_source_match is not None
    assert other.cross_source_match.rule == MatchRule.URL


# ----------------------------------------- rule 2: company + title + location


@pytest.mark.asyncio
async def test_company_title_location_with_normalization(db_session) -> None:
    dedup = DeduplicationService(db_session)
    root = await _upsert(
        dedup,
        _job(
            "linkedin",
            "li-1",
            title="Sr. Software Engineer (m/f/d)",
            company="Acme, Inc.",
            location="San Francisco Bay Area",
        ),
    )
    dup = await _upsert(
        dedup,
        _job(
            "yc",
            "yc-1",
            title="Senior Software Engineer - Acme",
            company="ACME",
            location="San Francisco, CA, US / Remote (US)",
        ),
        1,
    )
    assert dup.cross_source_match is not None
    assert dup.cross_source_match.rule == MatchRule.COMPANY_TITLE_LOCATION
    assert dup.job.canonical_job_id == root.job.id


@pytest.mark.asyncio
async def test_same_title_and_company_different_locations_not_merged(db_session) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("linkedin", "li-1", location="Athens, Attica, Greece"))
    other = await _upsert(
        dedup, _job("career_site", "cs-1", location="Heraklion, Region of Crete, Greece"), 1
    )
    assert other.cross_source_match is None
    assert other.job.canonical_job_id is None


@pytest.mark.asyncio
async def test_similar_but_different_titles_not_merged(db_session) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("linkedin", "li-1", title="Senior Software Engineer"))
    for i, title in enumerate(["Software Engineer", "Staff Software Engineer", "Senior Software Engineer II"]):
        result = await _upsert(dedup, _job("indeed", f"in-{i}", title=title), i + 1)
        assert result.cross_source_match is None, title


@pytest.mark.asyncio
async def test_different_companies_not_merged(db_session) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("linkedin", "li-1", company="Acme"))
    other = await _upsert(dedup, _job("indeed", "in-1", company="Acme Robotics"), 1)
    assert other.cross_source_match is None


@pytest.mark.asyncio
async def test_same_source_same_title_jobs_are_never_linked(db_session) -> None:
    """Legitimate distinct postings on one source (e.g. two openings) stay separate."""
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("career_site", "cs-1", job_url=None))
    second = await _upsert(dedup, _job("career_site", "cs-2", job_url=None), 1)
    assert second.cross_source_match is None
    assert len(await _jobs(db_session)) == 2


@pytest.mark.asyncio
async def test_same_source_jobs_not_linked_through_a_third_source(db_session) -> None:
    dedup = DeduplicationService(db_session)
    li_1 = await _upsert(dedup, _job("linkedin", "li-1"))
    indeed = await _upsert(dedup, _job("indeed", "in-1"), 1)
    assert indeed.job.canonical_job_id == li_1.job.id
    li_2 = await _upsert(dedup, _job("linkedin", "li-2"), 2)
    assert li_2.cross_source_match is None


# --------------------------------------------- rule 3: location missing


@pytest.mark.asyncio
async def test_company_title_match_when_location_missing(db_session) -> None:
    dedup = DeduplicationService(db_session)
    root = await _upsert(dedup, _job("linkedin", "li-1", location="Austin, TX"))
    dup = await _upsert(dedup, _job("wellfound", "wf-1", location=None), 1)
    assert dup.cross_source_match is not None
    assert dup.cross_source_match.rule == MatchRule.COMPANY_TITLE
    assert dup.job.canonical_job_id == root.job.id


@pytest.mark.asyncio
async def test_missing_location_is_ambiguous_with_several_locations(db_session) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("linkedin", "li-1", location="Austin, TX"))
    await _upsert(dedup, _job("indeed", "in-1", location="Boston, MA"), 1)
    unknown = await _upsert(dedup, _job("wellfound", "wf-1", location=None), 2)
    assert unknown.cross_source_match is None


@pytest.mark.asyncio
async def test_known_location_does_not_attach_to_unknown_when_conflict_exists(
    db_session,
) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("linkedin", "li-1", location=None))
    await _upsert(dedup, _job("indeed", "in-1", location="Boston, MA"), 1)
    result = await _upsert(dedup, _job("yc", "yc-1", location="Austin, TX"), 2)
    assert result.cross_source_match is None


@pytest.mark.asyncio
async def test_broad_location_is_not_merged_with_a_city(db_session) -> None:
    dedup = DeduplicationService(db_session)
    await _upsert(dedup, _job("naukri", "nk-1", location="India"))
    result = await _upsert(
        dedup, _job("career_site", "cs-1", location="Mumbai, Maharashtra, India"), 1
    )
    assert result.cross_source_match is None


# ------------------------------------------------------------- canonical chain


@pytest.mark.asyncio
async def test_duplicates_point_to_earliest_root(db_session) -> None:
    dedup = DeduplicationService(db_session)
    root = await _upsert(dedup, _job("linkedin", "li-1"))
    second = await _upsert(dedup, _job("indeed", "in-1"), 1)
    third = await _upsert(dedup, _job("yc", "yc-1"), 2)
    assert second.job.canonical_job_id == root.job.id
    assert third.job.canonical_job_id == root.job.id

    # Matching only the duplicate (by URL) still resolves to the root.
    fourth = await _upsert(
        dedup,
        _job("wellfound", "wf-1", job_url=second.job.job_url, title="X", company="Y"),
        3,
    )
    assert fourth.cross_source_match is not None
    assert fourth.cross_source_match.matched_job_id == second.job.id
    assert fourth.job.canonical_job_id == root.job.id


@pytest.mark.asyncio
async def test_reupsert_keeps_identity_and_link(db_session) -> None:
    dedup = DeduplicationService(db_session)
    root = await _upsert(dedup, _job("linkedin", "li-1"))
    dup = await _upsert(dedup, _job("indeed", "in-1"), 1)

    again = await _upsert(dedup, _job("indeed", "in-1"), 2)
    assert again.action == UpsertAction.UNCHANGED
    assert again.job.id == dup.job.id
    assert again.job.canonical_job_id == root.job.id

    changed = await _upsert(dedup, _job("indeed", "in-1", description="new copy"), 3)
    assert changed.action == UpsertAction.UPDATED
    assert changed.job.canonical_job_id == root.job.id
    await db_session.commit()

    count = await db_session.scalar(select(func.count()).select_from(Job))
    assert count == 2


@pytest.mark.asyncio
async def test_update_backfills_missing_match_keys(db_session) -> None:
    dedup = DeduplicationService(db_session)
    created = await _upsert(dedup, _job("linkedin", "li-1"))
    created.job.company_key = None
    created.job.title_key = None
    created.job.canonical_url = None
    await db_session.flush()

    again = await _upsert(dedup, _job("linkedin", "li-1"), 1)
    assert again.job.company_key == "acme"
    assert again.job.title_key == "senior software engineer"
    assert again.job.canonical_url == "linkedin.example/jobs/li-1"


# ------------------------------------------------------- ingestion pipeline


@pytest.mark.asyncio
async def test_ingestion_links_jobs_across_sources(session_factory) -> None:
    yc_client = AsyncMock()
    yc_client.run_actor_and_get_items = AsyncMock(
        return_value=[
            {
                "jobId": "QWdOU88-full-stack-developer",
                "title": "Full Stack Developer - Bountiful",
                "companyName": "Bountiful",
                "location": "San Francisco, CA, US",
                "url": "https://www.ycombinator.com/companies/bountiful/jobs/QWdOU88",
            },
            {
                "jobId": "other",
                "title": "Data Scientist",
                "companyName": "Bountiful",
                "location": "San Francisco, CA, US",
            },
        ]
    )
    yc_client.aclose = AsyncMock()
    cs_client = AsyncMock()
    cs_client.run_actor_and_get_items = AsyncMock(
        return_value=[
            {
                "id": 2403600001,
                "title": "Full-Stack Developer",
                "organization": "Bountiful, Inc.",
                "locations_derived": ["San Francisco, California, United States"],
                "url": "https://jobs.ashbyhq.com/bountiful/abc",
            },
            {
                "id": 2403600002,
                "title": "Full-Stack Developer",
                "organization": "Bountiful",
                "locations_derived": ["Fresno, California, United States"],
                "url": "https://jobs.ashbyhq.com/bountiful/def",
            },
        ]
    )
    cs_client.aclose = AsyncMock()

    registry = JobSourceRegistry()
    registry.register(YCJobSource(apify_client=yc_client))
    registry.register(CareerSiteJobSource(apify_client=cs_client))
    queue = InMemoryQueue()
    service = IngestionService(session_factory=session_factory, registry=registry, queue=queue)
    queue.set_handler(service.process_message)

    await service.start_run("yc", {})
    await queue.drain()
    run = await service.start_run("career_site", {})
    await queue.drain()
    record = await service.get_run(run)
    assert record is not None and record.jobs_created == 2

    async with session_factory() as session:
        rows = {
            (r.source, r.source_job_id): r
            for r in (await session.execute(select(Job))).scalars().all()
        }
    assert len(rows) == 4
    yc_root = rows[("yc", "QWdOU88-full-stack-developer")]
    sf = rows[("career_site", "2403600001")]
    fresno = rows[("career_site", "2403600002")]
    assert sf.canonical_job_id == yc_root.id
    assert sf.dedup_rule == "company_title_location"
    assert sf.raw_data["organization"] == "Bountiful, Inc."
    assert fresno.canonical_job_id is None
    assert rows[("yc", "other")].canonical_job_id is None
