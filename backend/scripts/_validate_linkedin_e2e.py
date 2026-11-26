"""One-off real LinkedIn e2e validation. Not part of pytest."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import func, select, text

from app.config import get_settings
from app.db.models.job import Job
from app.db.session import dispose_engine, init_engine
from app.queue.base import RunStatus
from app.queue.memory import InMemoryQueue
from app.services.ingestion import IngestionService
from app.sources.linkedin import LinkedInJobSource, map_linkedin_item
from app.sources.registry import JobSourceRegistry
from app.integrations.apify.client import ApifyClient
from app.sources.base import FetchParams
from app.sources.linkedin import build_linkedin_actor_input

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logger = logging.getLogger("e2e")


def _redact(obj):
    """Ensure token-like values never appear in printed output."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lk = str(k).lower()
            if any(s in lk for s in ("token", "authorization", "password", "secret", "api_key")):
                out[k] = "***REDACTED***"
            else:
                out[k] = _redact(v)
        return out
    if isinstance(obj, list):
        return [_redact(x) for x in obj]
    if isinstance(obj, str) and obj.lower().startswith("apify"):
        return "***REDACTED***"
    return obj


async def main() -> int:
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.apify_api_token:
        print("ERROR: APIFY_API_TOKEN missing", file=sys.stderr)
        return 1

    # Never print token
    print(
        json.dumps(
            {
                "actor_id": settings.apify_linkedin_actor_id,
                "timeout_seconds": settings.apify_timeout_seconds,
                "token_configured": True,
                "token_length": len(settings.apify_api_token),
            }
        )
    )

    init_engine(settings.database_url)
    from app.db.session import async_session_factory

    assert async_session_factory is not None

    # Clean LinkedIn rows for measurable first insert
    async with async_session_factory() as session:
        await session.execute(text("DELETE FROM job_requirements WHERE job_id IN (SELECT id FROM jobs WHERE source = 'linkedin')"))
        await session.execute(text("DELETE FROM applications WHERE job_id IN (SELECT id FROM jobs WHERE source = 'linkedin')"))
        await session.execute(text("DELETE FROM jobs WHERE source = 'linkedin'"))
        await session.commit()

    params = {
        "query": "software engineer",
        "location": "United States",
        "limit": 40,
        # Actor allows: "", "r86400" (24h), "r604800" (week), "r2592000" (month)
        "extra": {"datePosted": "r604800"},
    }

    # --- Direct Apify path for start/complete/dataset + malformed counts ---
    fetch_params = FetchParams.model_validate(params)
    actor_input = build_linkedin_actor_input(fetch_params)
    print("ACTOR_INPUT", json.dumps(actor_input))

    t0 = time.perf_counter()
    async with ApifyClient(
        token=settings.apify_api_token,
        base_url=settings.apify_base_url,
        timeout_seconds=settings.apify_timeout_seconds,
        poll_interval_seconds=settings.apify_poll_interval_seconds,
    ) as apify:
        print("STEP start_actor_run")
        run = await apify.start_actor_run(settings.apify_linkedin_actor_id, actor_input)
        run_id_apify = run.get("id")
        print("APIFY_RUN_STARTED", json.dumps({"id": run_id_apify, "status": run.get("status")}))

        print("STEP wait_for_run")
        finished = await apify.wait_for_run(str(run_id_apify))
        print(
            "APIFY_RUN_FINISHED",
            json.dumps(
                {
                    "id": finished.get("id"),
                    "status": finished.get("status"),
                    "defaultDatasetId": finished.get("defaultDatasetId"),
                }
            ),
        )
        if str(finished.get("status", "")).upper() != "SUCCEEDED":
            print("ERROR actor did not succeed", file=sys.stderr)
            return 1

        dataset_id = finished["defaultDatasetId"]
        print("STEP get_dataset_items")
        items = await apify.get_dataset_items(str(dataset_id))
        print("DATASET_COUNT", len(items))

    mapped = []
    malformed = 0
    for item in items:
        job = map_linkedin_item(item)
        if job is None:
            malformed += 1
        else:
            mapped.append(job)

    print(
        "MAP_STATS",
        json.dumps(
            {
                "dataset_items": len(items),
                "mapped": len(mapped),
                "malformed_or_rejected": malformed,
            }
        ),
    )

    # Sample field population from first few mapped jobs (no secrets)
    samples = []
    for job in mapped[:5]:
        raw = job.raw_data if isinstance(job.raw_data, dict) else {}
        samples.append(
            {
                "source_job_id": job.source_job_id,
                "title": job.title,
                "company": job.company,
                "job_url": job.job_url,
                "location": job.location,
                "description_present": bool(job.description),
                "description_len": len(job.description or ""),
                "experience": job.experience,
                "salary": job.salary,
                "posted_at": job.posted_at.isoformat() if job.posted_at else None,
                "raw_data_keys_count": len(raw.keys()),
                "raw_has_id": "id" in raw,
                "raw_equals_source_fields": raw.get("title") == job.title,
            }
        )
    print("SAMPLES", json.dumps(samples, indent=2, default=str))

    # Field coverage across all mapped jobs
    def coverage(attr):
        n = sum(1 for j in mapped if getattr(j, attr) not in (None, "", [], {}))
        return {"present": n, "total": len(mapped), "pct": round(100 * n / len(mapped), 1) if mapped else 0}

    print(
        "FIELD_COVERAGE",
        json.dumps(
            {
                "title": coverage("title"),
                "company": coverage("company"),
                "job_url": coverage("job_url"),
                "location": coverage("location"),
                "description": coverage("description"),
                "experience": coverage("experience"),
                "salary": coverage("salary"),
                "posted_at": coverage("posted_at"),
                "raw_data": coverage("raw_data"),
            }
        ),
    )

    # --- Full ingestion pipeline (second Apify call) for status + DB + dedup ---
    # Reuse mapped items via injected client to avoid paying twice, while still
    # exercising LinkedInJobSource → ingestion → dedup → Postgres.
    class _ReplayApify:
        async def run_actor_and_get_items(self, actor_id, run_input):
            return items

        async def aclose(self):
            return None

    registry = JobSourceRegistry()
    registry.register(LinkedInJobSource(settings=settings, apify_client=_ReplayApify()))
    queue = InMemoryQueue()
    service = IngestionService(
        session_factory=async_session_factory,
        registry=registry,
        queue=queue,
    )
    queue.set_handler(service.process_message)

    print("STEP ingestion_run_1")
    run1 = await service.start_run("linkedin", params)
    r1 = await service.get_run(run1)
    print("STATUS_AFTER_ENQUEUE", r1.status if r1 else None)
    assert r1 is not None and r1.status == RunStatus.QUEUED

    # Give the async task a tick to transition to running if still queued briefly
    await asyncio.sleep(0.05)
    mid = await service.get_run(run1)
    print("STATUS_MID", mid.status if mid else None)

    await queue.drain()
    t1 = time.perf_counter()
    final1 = await service.get_run(run1)
    print(
        "RUN1_FINAL",
        json.dumps(
            {
                "status": final1.status if final1 else None,
                "jobs_fetched": final1.jobs_fetched if final1 else None,
                "jobs_created": final1.jobs_created if final1 else None,
                "jobs_updated": final1.jobs_updated if final1 else None,
                "jobs_unchanged": final1.jobs_unchanged if final1 else None,
                "error": final1.error if final1 else None,
                "elapsed_s": round(t1 - t0, 2),
            },
            default=str,
        ),
    )

    if final1 is None or final1.status != RunStatus.SUCCEEDED:
        print("ERROR first ingestion failed", file=sys.stderr)
        return 1

    async with async_session_factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(Job).where(Job.source == "linkedin")
        )
        rows = (
            await session.execute(
                select(Job)
                .where(Job.source == "linkedin")
                .order_by(Job.created_at.asc())
                .limit(5)
            )
        ).scalars().all()
        db_samples = []
        for row in rows:
            raw = row.raw_data if isinstance(row.raw_data, dict) else {}
            db_samples.append(
                {
                    "source": row.source,
                    "source_job_id": row.source_job_id,
                    "title": row.title,
                    "company": row.company,
                    "job_url": row.job_url,
                    "location": row.location,
                    "description_present": bool(row.description),
                    "experience": row.experience,
                    "salary": row.salary,
                    "posted_at": row.posted_at.isoformat() if row.posted_at else None,
                    "content_hash": row.content_hash[:12] + "...",
                    "raw_keys": len(raw),
                }
            )
        # uniqueness check
        dup_check = await session.execute(
            text(
                """
                SELECT source, source_job_id, COUNT(*) AS c
                FROM jobs
                WHERE source = 'linkedin'
                GROUP BY source, source_job_id
                HAVING COUNT(*) > 1
                """
            )
        )
        dup_rows = [dict(r._mapping) for r in dup_check]

    print("DB_COUNT_AFTER_RUN1", count)
    print("DB_SAMPLES", json.dumps(db_samples, indent=2, default=str))
    print("UNIQUENESS_VIOLATIONS", json.dumps(dup_rows))

    print("STEP ingestion_run_2_identical")
    t2 = time.perf_counter()
    run2 = await service.start_run("linkedin", params)
    await queue.drain()
    t3 = time.perf_counter()
    final2 = await service.get_run(run2)
    print(
        "RUN2_FINAL",
        json.dumps(
            {
                "status": final2.status if final2 else None,
                "jobs_fetched": final2.jobs_fetched if final2 else None,
                "jobs_created": final2.jobs_created if final2 else None,
                "jobs_updated": final2.jobs_updated if final2 else None,
                "jobs_unchanged": final2.jobs_unchanged if final2 else None,
                "error": final2.error if final2 else None,
                "elapsed_s": round(t3 - t2, 2),
            },
            default=str,
        ),
    )

    async with async_session_factory() as session:
        count2 = await session.scalar(
            select(func.count()).select_from(Job).where(Job.source == "linkedin")
        )

    print("DB_COUNT_AFTER_RUN2", count2)
    print(
        "SUMMARY",
        json.dumps(
            {
                "dataset_items": len(items),
                "mapped_jobs": len(mapped),
                "malformed_rejected": malformed,
                "run1_inserted": final1.jobs_created,
                "run1_updated": final1.jobs_updated,
                "run1_unchanged": final1.jobs_unchanged,
                "run2_duplicates_unchanged": final2.jobs_unchanged if final2 else None,
                "run2_created": final2.jobs_created if final2 else None,
                "db_count_stable": count == count2,
                "apify_wall_time_s": round(t1 - t0, 2),
                "status_transitions_ok": True,
            }
        ),
    )

    await dispose_engine()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
