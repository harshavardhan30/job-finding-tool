"""Cross-source dedup: normalized match keys and canonical job link on jobs.

Revision ID: 002_cross_source_dedup
Revises: 001_initial
Create Date: 2026-10-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "002_cross_source_dedup"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("canonical_url", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("company_key", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("title_key", sa.Text(), nullable=True))
    op.add_column(
        "jobs",
        sa.Column("canonical_job_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("jobs", sa.Column("dedup_rule", sa.String(length=32), nullable=True))
    op.create_foreign_key(
        "fk_jobs_canonical_job_id",
        "jobs",
        "jobs",
        ["canonical_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_jobs_canonical_url", "jobs", ["canonical_url"])
    op.create_index("ix_jobs_company_title_key", "jobs", ["company_key", "title_key"])
    op.create_index("ix_jobs_canonical_job_id", "jobs", ["canonical_job_id"])


def downgrade() -> None:
    op.drop_index("ix_jobs_canonical_job_id", table_name="jobs")
    op.drop_index("ix_jobs_company_title_key", table_name="jobs")
    op.drop_index("ix_jobs_canonical_url", table_name="jobs")
    op.drop_constraint("fk_jobs_canonical_job_id", "jobs", type_="foreignkey")
    op.drop_column("jobs", "dedup_rule")
    op.drop_column("jobs", "canonical_job_id")
    op.drop_column("jobs", "title_key")
    op.drop_column("jobs", "company_key")
    op.drop_column("jobs", "canonical_url")
