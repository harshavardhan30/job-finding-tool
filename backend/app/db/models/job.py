"""Job listing model."""

from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.db.models.application import Application
    from app.db.models.job_requirement import JobRequirement
    from app.db.models.job_source import JobSource


class Job(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source", "source_job_id", name="uq_jobs_source_source_job_id"),
        Index("ix_jobs_content_hash", "content_hash"),
        Index("ix_jobs_company", "company"),
        Index("ix_jobs_posted_at", "posted_at"),
        Index("ix_jobs_canonical_url", "canonical_url"),
        Index("ix_jobs_company_title_key", "company_key", "title_key"),
        Index("ix_jobs_canonical_job_id", "canonical_job_id"),
    )

    source_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("job_sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_job_id: Mapped[str] = mapped_column(String(512), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    company: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    employment_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    work_arrangement: Mapped[str | None] = mapped_column(String(128), nullable=True)
    salary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    experience: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB, nullable=True)
    skills: Mapped[list[Any] | dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    raw_data: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    # Cross-source dedup: normalized match keys + link to the canonical listing.
    # A row with canonical_job_id set is the same underlying job seen on another source;
    # it is kept (with its raw_data) rather than merged or deleted.
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    title_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_job_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    dedup_rule: Mapped[str | None] = mapped_column(String(32), nullable=True)

    job_source: Mapped["JobSource | None"] = relationship(back_populates="jobs")
    requirements: Mapped[list["JobRequirement"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )
    applications: Mapped[list["Application"]] = relationship(back_populates="job")
