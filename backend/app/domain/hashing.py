"""Deterministic hashing for content change detection and soft fingerprints."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.domain.normalized_job import NormalizedJob

_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return _WHITESPACE_RE.sub(" ", value.strip().lower())


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def compute_content_hash(job: NormalizedJob) -> str:
    """
    Hash of fields that define listing content for change detection.

    Excludes first/last seen timestamps (not part of NormalizedJob).
    Includes raw_data so silent source payload changes are detected.
    """
    payload = {
        "source": job.source,
        "source_job_id": job.source_job_id,
        "title": job.title,
        "company": job.company,
        "company_url": job.company_url,
        "job_url": job.job_url,
        "description": job.description,
        "location": job.location,
        "employment_type": job.employment_type,
        "work_arrangement": job.work_arrangement,
        "salary": job.salary,
        "experience": job.experience,
        "skills": job.skills,
        "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        "raw_data": job.raw_data,
        "requirements": [r.model_dump(mode="json") for r in job.requirements],
    }
    digest = hashlib.sha256(_stable_json(payload).encode("utf-8"))
    return digest.hexdigest()


def compute_fingerprint(
    title: str | None,
    company: str | None,
    location: str | None,
) -> str:
    """
    Soft cross-source fingerprint for future near-duplicate detection.

    Does not auto-merge; callers may log/flag matches only.
    """
    parts = [
        _normalize_text(title),
        _normalize_text(company),
        _normalize_text(location),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8"))
    return digest.hexdigest()
