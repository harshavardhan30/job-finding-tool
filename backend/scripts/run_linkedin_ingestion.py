#!/usr/bin/env python3
"""
Manual / local integration path for LinkedIn Apify ingestion.

Requires a real APIFY_API_TOKEN in backend/.env (or the environment).
Does NOT run during pytest.

Usage (from backend/):

  python scripts/run_linkedin_ingestion.py
  python scripts/run_linkedin_ingestion.py --keywords "python developer" --location "Remote" --limit 5
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Ensure backend root is on sys.path when invoked as a script
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings  # noqa: E402
from app.sources.base import FetchParams  # noqa: E402
from app.sources.linkedin import LinkedInJobSource  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run LinkedIn Apify scraper once")
    parser.add_argument("--keywords", default="software engineer")
    parser.add_argument("--location", default="United States")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--date-posted", dest="date_posted", default=None)
    parser.add_argument("--easy-apply", dest="easy_apply", action="store_true")
    parser.add_argument(
        "--dump-raw",
        action="store_true",
        help="Print first job raw_data keys for inspection",
    )
    return parser.parse_args()


async def main() -> int:
    args = parse_args()
    settings = get_settings()
    if not settings.apify_api_token:
        print(
            "ERROR: APIFY_API_TOKEN is not set. "
            "Add it to backend/.env and retry.",
            file=sys.stderr,
        )
        return 1

    extras: dict = {}
    if args.date_posted:
        extras["datePosted"] = args.date_posted
    if args.easy_apply:
        extras["easyApply"] = True

    params = FetchParams(
        query=args.keywords,
        location=args.location,
        limit=args.limit,
        extra=extras,
    )

    source = LinkedInJobSource(settings=settings)
    print(
        f"Running LinkedIn actor {settings.apify_linkedin_actor_id} "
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
            "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        }
        print(json.dumps(summary, indent=2))
        if args.dump_raw and isinstance(job.raw_data, dict):
            print("raw_data keys:", sorted(job.raw_data.keys()))
        print("---")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
