"""Deterministic fake job source for local development and tests."""

from datetime import datetime, timezone

from app.domain.normalized_job import NormalizedJob, NormalizedRequirement
from app.sources.base import FetchParams, JobSource


class FakeJobSource(JobSource):
    key = "fake"
    display_name = "Fake Job Source"

    def __init__(self, jobs: list[NormalizedJob] | None = None) -> None:
        self._jobs = jobs

    async def fetch(self, params: FetchParams | None = None) -> list[NormalizedJob]:
        params = params or FetchParams()
        jobs = self._jobs if self._jobs is not None else self._default_jobs()

        if params.query:
            q = params.query.lower()
            jobs = [
                j
                for j in jobs
                if q in j.title.lower() or (j.company and q in j.company.lower())
            ]

        if params.location:
            loc = params.location.lower()
            jobs = [j for j in jobs if j.location and loc in j.location.lower()]

        if params.limit is not None:
            jobs = jobs[: params.limit]

        return jobs

    def _default_jobs(self) -> list[NormalizedJob]:
        posted = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        return [
            NormalizedJob(
                source=self.key,
                source_job_id="fake-001",
                title="Backend Engineer",
                company="Acme Corp",
                company_url="https://acme.example",
                job_url="https://jobs.example/fake-001",
                description="Build APIs with FastAPI and PostgreSQL.",
                location="Remote",
                employment_type="full-time",
                work_arrangement="remote",
                salary={"min": 120000, "max": 150000, "currency": "USD"},
                experience={"years_min": 3},
                skills=["Python", "FastAPI", "PostgreSQL"],
                posted_at=posted,
                raw_data={"id": "fake-001", "board": "fake"},
                requirements=[
                    NormalizedRequirement(
                        requirement_type="skill",
                        value="Python",
                        is_required=True,
                    ),
                    NormalizedRequirement(
                        requirement_type="skill",
                        value="PostgreSQL",
                        is_required=True,
                    ),
                ],
            ),
            NormalizedJob(
                source=self.key,
                source_job_id="fake-002",
                title="Data Engineer",
                company="Globex",
                company_url=None,
                job_url="https://jobs.example/fake-002",
                description="Pipelines and warehouse modeling.",
                location="Bengaluru, India",
                employment_type="full-time",
                work_arrangement="hybrid",
                salary=None,
                experience=None,
                skills=["Python", "SQL", "dbt"],
                posted_at=posted,
                raw_data={"id": "fake-002", "board": "fake"},
                requirements=[
                    NormalizedRequirement(
                        requirement_type="skill",
                        value="SQL",
                        is_required=True,
                    ),
                ],
            ),
            NormalizedJob(
                source=self.key,
                source_job_id="fake-003",
                title="Frontend Engineer",
                company="Initech",
                company_url="https://initech.example",
                job_url="https://jobs.example/fake-003",
                description=None,
                location="San Francisco, CA",
                employment_type="contract",
                work_arrangement="onsite",
                salary={"currency": "USD", "period": "hourly", "min": 70},
                experience={"years_min": 2, "years_max": 5},
                skills=["TypeScript", "React"],
                posted_at=None,
                raw_data={"id": "fake-003", "board": "fake", "sparse": True},
                requirements=[],
            ),
        ]
