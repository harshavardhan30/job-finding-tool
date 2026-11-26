"""Job search API tests (stored jobs only)."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient

from app.api.jobs import make_snippet
from app.domain.normalized_job import NormalizedJob
from app.services.deduplication import DeduplicationService

T0 = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _job(source: str, source_job_id: str, **overrides) -> NormalizedJob:
    base = {
        "source": source,
        "source_job_id": source_job_id,
        "title": "Backend Engineer",
        "company": "Acme",
        "location": "Austin, TX",
        "job_url": f"https://{source}.example/jobs/{source_job_id}",
        "description": "Build APIs",
        "posted_at": T0,
        "raw_data": {"id": source_job_id},
    }
    base.update(overrides)
    return NormalizedJob(**base)


@pytest.fixture
async def seeded(session_factory) -> None:
    jobs = [
        _job(
            "linkedin",
            "li-1",
            title="Senior Python Developer",
            company="Globex",
            location="San Francisco, California, United States",
            description="<p>Django &amp; FastAPI services</p>",
            salary={"min": 150000, "max": 190000, "currency": "USD"},
            skills=["Python", "Django"],
            experience={"years_min": 6, "years_max": 10},
            posted_at=T0 + timedelta(days=2),
        ),
        _job(
            "yc",
            "yc-1",
            title="Full Stack Engineer",
            company="Initech",
            location="Remote (US)",
            work_arrangement="remote",
            experience={"raw": "1+ years", "years_min": 1},
            posted_at=T0 + timedelta(days=1),
        ),
        _job(
            "naukri",
            "nk-1",
            title="Data Engineer",
            company="Hooli",
            location="Bengaluru, Karnataka, India",
            experience={"level": "2-5", "years_min": 2, "years_max": 5},
            posted_at=None,
        ),
        _job(
            "career_site",
            "cs-1",
            title="Site Reliability Engineer",
            company="Umbrella",
            location="Mumbai",
            description=None,
            experience=None,
            job_url=None,
            posted_at=None,
        ),
        # Same underlying job as li-1 on another source -> hidden duplicate.
        _job(
            "indeed",
            "in-1",
            title="Sr. Python Developer",
            company="Globex, Inc.",
            location="San Francisco, CA",
            posted_at=T0 + timedelta(days=2),
        ),
    ]
    async with session_factory() as session:
        dedup = DeduplicationService(session)
        for i, job in enumerate(jobs):
            await dedup.upsert(job, source_id=None, seen_at=T0 + timedelta(minutes=i))
        await session.commit()


async def _search(client: AsyncClient, **params):
    response = await client.get("/api/v1/jobs", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _titles(body) -> list[str]:
    return [item["title"] for item in body["items"]]


@pytest.mark.asyncio
async def test_default_listing_hides_duplicates_and_orders_by_posted_date(
    client, seeded
) -> None:
    body = await _search(client)
    assert body["total"] == 4
    # Newest posted_at first; jobs with no posted_at sort last (newest first-seen first).
    assert _titles(body) == [
        "Senior Python Developer",
        "Full Stack Engineer",
        "Site Reliability Engineer",
        "Data Engineer",
    ]
    assert "Sr. Python Developer" not in _titles(body)


@pytest.mark.asyncio
async def test_duplicate_is_reported_as_also_on_with_its_own_url(client, seeded) -> None:
    body = await _search(client, q="python")
    assert body["total"] == 1
    item = body["items"][0]
    assert item["source"] == "linkedin"
    assert item["also_on"] == [
        {"source": "indeed", "job_url": "https://indeed.example/jobs/in-1"}
    ]


@pytest.mark.asyncio
async def test_include_duplicates_returns_every_row(client, seeded) -> None:
    body = await _search(client, include_duplicates=True)
    assert body["total"] == 5
    assert all(item["also_on"] == [] for item in body["items"])


@pytest.mark.asyncio
async def test_keyword_matches_title_company_description_and_skills(client, seeded) -> None:
    assert _titles(await _search(client, q="reliability")) == ["Site Reliability Engineer"]
    assert _titles(await _search(client, q="hooli")) == ["Data Engineer"]
    assert _titles(await _search(client, q="fastapi")) == ["Senior Python Developer"]
    assert _titles(await _search(client, q="django")) == ["Senior Python Developer"]
    assert (await _search(client, q="python rust"))["total"] == 0  # all tokens must match


@pytest.mark.asyncio
async def test_wildcard_characters_are_literal(client, seeded) -> None:
    assert (await _search(client, q="%"))["total"] == 0
    assert (await _search(client, q="_"))["total"] == 0


@pytest.mark.asyncio
async def test_location_filter_uses_city_and_synonyms(client, seeded) -> None:
    assert _titles(await _search(client, location="San Francisco, CA")) == [
        "Senior Python Developer"
    ]
    assert _titles(await _search(client, location="Bangalore")) == ["Data Engineer"]
    assert _titles(await _search(client, location="Mumbai")) == ["Site Reliability Engineer"]
    assert (await _search(client, location="Paris"))["total"] == 0


@pytest.mark.asyncio
async def test_remote_location_matches_remote_work_arrangement(client, seeded) -> None:
    assert _titles(await _search(client, location="remote")) == ["Full Stack Engineer"]


@pytest.mark.asyncio
async def test_source_filter_single_and_multiple(client, seeded) -> None:
    assert _titles(await _search(client, source="yc")) == ["Full Stack Engineer"]
    both = await _search(client, source=["yc", "naukri"])
    assert sorted(_titles(both)) == ["Data Engineer", "Full Stack Engineer"]


@pytest.mark.asyncio
async def test_experience_filter_excludes_jobs_without_experience_data(
    client, seeded
) -> None:
    assert _titles(await _search(client, experience="0-2")) == ["Full Stack Engineer"]
    assert _titles(await _search(client, experience="2-5")) == ["Data Engineer"]
    assert _titles(await _search(client, experience="5-10")) == ["Senior Python Developer"]
    assert (await _search(client, experience="10+"))["total"] == 0
    # The job with no experience data never appears under any bucket.
    for bucket in ("0-2", "2-5", "5-10", "10+"):
        assert "Site Reliability Engineer" not in _titles(
            await _search(client, experience=bucket)
        )


@pytest.mark.asyncio
async def test_invalid_experience_bucket_rejected(client, seeded) -> None:
    response = await client.get("/api/v1/jobs", params={"experience": "99"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_combined_filters(client, seeded) -> None:
    body = await _search(client, q="engineer", source=["yc", "naukri"], experience="2-5")
    assert _titles(body) == ["Data Engineer"]


@pytest.mark.asyncio
async def test_missing_fields_are_null_not_fabricated(client, seeded) -> None:
    body = await _search(client, q="reliability")
    item = body["items"][0]
    assert item["job_url"] is None
    assert item["description_snippet"] is None
    assert item["salary"] is None
    assert item["skills"] is None
    assert item["posted_at"] is None
    assert item["experience"] is None


@pytest.mark.asyncio
async def test_stored_fields_returned_as_is(client, seeded) -> None:
    item = (await _search(client, q="python"))["items"][0]
    assert item["salary"] == {"min": 150000, "max": 190000, "currency": "USD"}
    assert item["skills"] == ["Python", "Django"]
    assert item["job_url"] == "https://linkedin.example/jobs/li-1"
    assert item["description_snippet"] == "Django & FastAPI services"
    assert item["company"] == "Globex"


@pytest.mark.asyncio
async def test_pagination(client, seeded) -> None:
    first = await _search(client, limit=2, offset=0)
    second = await _search(client, limit=2, offset=2)
    third = await _search(client, limit=2, offset=4)
    assert first["total"] == second["total"] == 4
    assert len(first["items"]) == len(second["items"]) == 2
    assert third["items"] == []
    ids = [i["id"] for i in first["items"] + second["items"]]
    assert len(set(ids)) == 4


@pytest.mark.asyncio
async def test_limit_bounds_validated(client, seeded) -> None:
    assert (await client.get("/api/v1/jobs", params={"limit": 0})).status_code == 422
    assert (await client.get("/api/v1/jobs", params={"limit": 101})).status_code == 422


@pytest.mark.asyncio
async def test_sources_endpoint_counts_non_duplicates_and_lists_registered(
    client, seeded
) -> None:
    response = await client.get("/api/v1/jobs/sources")
    assert response.status_code == 200
    counts = {row["source"]: row["count"] for row in response.json()}
    assert counts["linkedin"] == 1
    assert counts["indeed"] == 0  # its only job is a hidden duplicate
    assert counts["yc"] == 1
    assert counts["wellfound"] == 0  # registered but nothing stored
    assert "fake" not in counts


@pytest.mark.asyncio
async def test_empty_database_returns_empty_result(client, session_factory) -> None:
    body = await _search(client, q="anything")
    assert body == {"total": 0, "limit": 20, "offset": 0, "items": []}


def test_make_snippet() -> None:
    assert make_snippet(None) is None
    assert make_snippet("   ") is None
    assert make_snippet("<p>Hello &amp;   world</p>") == "Hello & world"
    long = "word " * 200
    snippet = make_snippet(long, 50)
    assert snippet is not None and snippet.endswith("…") and len(snippet) <= 51
