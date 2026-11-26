"""Deterministic job deduplication / upsert foundation."""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.job import Job
from app.db.repositories.jobs import JobRepository
from app.domain.hashing import compute_content_hash, compute_fingerprint
from app.domain.job_matching import (
    canonicalize_url,
    locations_compatible,
    normalize_company,
    normalize_title,
    parse_location,
)
from app.domain.normalized_job import NormalizedJob

logger = logging.getLogger(__name__)


class UpsertAction(StrEnum):
    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


class MatchRule(StrEnum):
    """Cross-source match signals, strongest first."""

    URL = "url"
    COMPANY_TITLE_LOCATION = "company_title_location"
    COMPANY_TITLE = "company_title"


@dataclass(frozen=True)
class CrossSourceMatch:
    rule: MatchRule
    canonical_job_id: UUID
    matched_job_id: UUID


@dataclass(frozen=True)
class MatchKeys:
    canonical_url: str | None
    company_key: str | None
    title_key: str | None

    @classmethod
    def from_normalized(cls, job: NormalizedJob) -> "MatchKeys":
        return cls(
            canonical_url=canonicalize_url(job.job_url),
            company_key=normalize_company(job.company),
            title_key=normalize_title(job.title, job.company),
        )


@dataclass(frozen=True)
class UpsertResult:
    action: UpsertAction
    job: Job
    content_hash: str
    fingerprint: str
    fingerprint_collision: bool = False
    cross_source_match: CrossSourceMatch | None = None


class DeduplicationService:
    """
    Primary identity: (source, source_job_id).
    Change detection: content_hash.
    Soft fingerprint: normalized (title, company, location) — flag only.
    Cross-source: before a new job is created, look for the same underlying job on
    another source and link it via canonical_job_id (never merged or deleted).
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._jobs = JobRepository(session)
        # In-memory fingerprint map for a single ingestion batch
        self._fingerprint_index: dict[str, UUID] = {}

    async def upsert(
        self,
        normalized: NormalizedJob,
        *,
        source_id: UUID | None,
        seen_at: datetime | None = None,
    ) -> UpsertResult:
        now = seen_at or datetime.now(timezone.utc)
        content_hash = compute_content_hash(normalized)
        fingerprint = compute_fingerprint(
            normalized.title,
            normalized.company,
            normalized.location,
        )
        keys = MatchKeys.from_normalized(normalized)

        fingerprint_collision = False
        existing_fp_job_id = self._fingerprint_index.get(fingerprint)
        if existing_fp_job_id is not None:
            fingerprint_collision = True

        existing = await self._jobs.get_by_source_identity(
            normalized.source,
            normalized.source_job_id,
        )

        if existing is None:
            match = await self.find_cross_source_match(normalized, keys)
            job = await self._jobs.create_from_normalized(
                normalized,
                source_id=source_id,
                content_hash=content_hash,
                seen_at=now,
            )
            self._apply_keys(job, keys)
            if match is not None:
                job.canonical_job_id = match.canonical_job_id
                job.dedup_rule = match.rule.value
                logger.info(
                    "Cross-source duplicate %s:%s -> canonical %s (rule=%s)",
                    normalized.source,
                    normalized.source_job_id,
                    match.canonical_job_id,
                    match.rule.value,
                )
            await self._session.flush()
            self._fingerprint_index[fingerprint] = job.id
            return UpsertResult(
                action=UpsertAction.CREATED,
                job=job,
                content_hash=content_hash,
                fingerprint=fingerprint,
                fingerprint_collision=fingerprint_collision,
                cross_source_match=match,
            )

        content_changed = existing.content_hash != content_hash
        job = await self._jobs.update_from_normalized(
            existing,
            normalized,
            content_hash=content_hash,
            content_changed=content_changed,
            seen_at=now,
        )
        # Keep match keys current (also backfills rows created before they existed).
        # Existing canonical links are not re-evaluated here.
        if self._apply_keys(job, keys):
            await self._session.flush()
        self._fingerprint_index[fingerprint] = job.id
        # Collision if another job in this batch shares fingerprint
        if existing_fp_job_id is not None and existing_fp_job_id != job.id:
            fingerprint_collision = True

        return UpsertResult(
            action=UpsertAction.UPDATED if content_changed else UpsertAction.UNCHANGED,
            job=job,
            content_hash=content_hash,
            fingerprint=fingerprint,
            fingerprint_collision=fingerprint_collision,
        )

    async def find_cross_source_match(
        self,
        normalized: NormalizedJob,
        keys: MatchKeys | None = None,
    ) -> CrossSourceMatch | None:
        """
        Deterministic lookup of the same underlying job on a different source.

        1. canonical job URL
        2. company + title + compatible location
        3. company + title when a location is missing on either side, only if exactly
           one canonical job is a candidate and no candidate has a conflicting location
        """
        keys = keys or MatchKeys.from_normalized(normalized)
        source = normalized.source

        if keys.canonical_url:
            candidates = await self._jobs.list_by_canonical_url(
                keys.canonical_url, exclude_source=source
            )
            match = await self._pick(candidates, source, MatchRule.URL)
            if match is not None:
                return match

        if not (keys.company_key and keys.title_key):
            return None
        candidates = await self._jobs.list_by_company_title(
            keys.company_key, keys.title_key, exclude_source=source
        )
        if not candidates:
            return None

        incoming_location = parse_location(normalized.location)
        if incoming_location is None:
            return await self._pick(
                candidates, source, MatchRule.COMPANY_TITLE, single_group=True
            )

        compatible: list[Job] = []
        unknown: list[Job] = []
        conflicting: list[Job] = []
        for candidate in candidates:
            location = parse_location(candidate.location)
            if location is None:
                unknown.append(candidate)
            elif locations_compatible(incoming_location, location):
                compatible.append(candidate)
            else:
                conflicting.append(candidate)

        if compatible:
            return await self._pick(compatible, source, MatchRule.COMPANY_TITLE_LOCATION)
        if unknown and not conflicting:
            return await self._pick(
                unknown, source, MatchRule.COMPANY_TITLE, single_group=True
            )
        return None

    async def _pick(
        self,
        candidates: list[Job],
        incoming_source: str,
        rule: MatchRule,
        *,
        single_group: bool = False,
    ) -> CrossSourceMatch | None:
        """Resolve candidates to canonical roots and choose the earliest-seen one."""
        if not candidates:
            return None
        by_id = {c.id: c for c in candidates}
        missing = [
            c.canonical_job_id
            for c in candidates
            if c.canonical_job_id is not None and c.canonical_job_id not in by_id
        ]
        for root in await self._jobs.list_by_ids(missing):
            by_id[root.id] = root

        root_to_candidates: dict[UUID, list[Job]] = {}
        for candidate in candidates:
            root = by_id.get(candidate.canonical_job_id or candidate.id, candidate)
            # Never link two listings of the same source through a third source.
            if root.source == incoming_source:
                continue
            root_to_candidates.setdefault(root.id, []).append(candidate)

        if not root_to_candidates:
            return None
        if single_group and len(root_to_candidates) > 1:
            return None

        root = min((by_id[rid] for rid in root_to_candidates), key=_seen_order)
        matched = min(root_to_candidates[root.id], key=_seen_order)
        return CrossSourceMatch(
            rule=rule,
            canonical_job_id=root.id,
            matched_job_id=matched.id,
        )

    @staticmethod
    def _apply_keys(job: Job, keys: MatchKeys) -> bool:
        changed = False
        for attr in ("canonical_url", "company_key", "title_key"):
            value = getattr(keys, attr)
            if getattr(job, attr) != value:
                setattr(job, attr, value)
                changed = True
        return changed


def _seen_order(job: Job) -> tuple:
    return (job.first_seen_at, job.source, job.source_job_id)
