#!/usr/bin/env python3
"""
Manual / local integration path for Indeed Apify ingestion.

Requires a real APIFY_API_TOKEN in backend/.env (or the environment).
Does NOT run during pytest.

Usage (from backend/):

  python scripts/run_indeed_ingestion.py
  python scripts/run_indeed_ingestion.py --query "python developer" --location "Austin, TX" --count 40
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.sources.base import FetchParams  # noqa: E402
from app.sources.indeed import IndeedJobSource  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Indeed Apify scraper once")
    parser.add_argument("--query", default="software engineer")
    parser.add_argument("--location", default="Austin, TX")
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--country", default="us")
    parser.add_argument("--posted-within-days", dest="posted_within_days", default="7")
    parser.add_argument("--radius-km", dest="radius_km", type=int, default=25)
    parser.add_argument("--dump-raw", action="store_true")
    return parser.parse_args()


async def main() -> int:
    args = parse_args()
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.apify_api_token:
        print(
            "ERROR: APIFY_API_TOKEN is not set. "
            "Add it to backend/.env and retry.",
            file=sys.stderr,
        )
        return 1

    extras: dict = {
        "country": args.country,
        "radiusKm": args.radius_km,
    }
    if args.posted_within_days:
        extras["postedWithinDays"] = args.posted_within_days

    params = FetchParams(
        query=args.query,
        location=args.location,
        limit=args.count,
        extra=extras,
    )

    source = IndeedJobSource(settings=settings)
    print(
        f"Running Indeed actor {settings.apify_indeed_actor_id} "
        f"(timeout={settings.apify_timeout_seconds}s)..."
    )
    jobs = await source.fetch(params)
    print(f"Normalized {len(jobs)} jobs\n")

    for job in jobs:
        summary = {
            "source_job_id": job.source_job_id,
            "title": job.title,
            "company": job.company,
            "location": job.location,
            "job_url": job.job_url,
            "employment_type": job.employment_type,
            "salary": job.salary,
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        }
        print(json.dumps(summary, indent=2, default=str))
        if args.dump_raw and isinstance(job.raw_data, dict):
            print("raw_data keys:", sorted(job.raw_data.keys()))
        print("---")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
