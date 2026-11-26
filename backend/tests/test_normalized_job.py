"""NormalizedJob and hashing tests."""

import pytest
from pydantic import ValidationError

from app.domain.hashing import compute_content_hash, compute_fingerprint
from app.domain.normalized_job import NormalizedJob


def test_normalized_job_requires_identity_and_title() -> None:
    with pytest.raises(ValidationError):
        NormalizedJob(source="", source_job_id="1", title="Engineer")

    with pytest.raises(ValidationError):
        NormalizedJob(source="fake", source_job_id="", title="Engineer")

    with pytest.raises(ValidationError):
        NormalizedJob(source="fake", source_job_id="1", title="")


def test_normalized_job_allows_null_optional_fields() -> None:
    job = NormalizedJob(
        source="fake",
        source_job_id="x",
        title="Engineer",
        company=None,
        description=None,
        salary=None,
        skills=None,
        raw_data={"keep": True},
    )
    assert job.company is None
    assert job.raw_data == {"keep": True}


def test_content_hash_stable_and_changes_with_content() -> None:
    a = NormalizedJob(
        source="fake",
        source_job_id="1",
        title="Engineer",
        company="Acme",
        raw_data={"v": 1},
    )
    b = NormalizedJob(
        source="fake",
        source_job_id="1",
        title="Engineer",
        company="Acme",
        raw_data={"v": 1},
    )
    c = NormalizedJob(
        source="fake",
        source_job_id="1",
        title="Senior Engineer",
        company="Acme",
        raw_data={"v": 1},
    )
    assert compute_content_hash(a) == compute_content_hash(b)
    assert compute_content_hash(a) != compute_content_hash(c)


def test_fingerprint_normalizes_whitespace_and_case() -> None:
    fp1 = compute_fingerprint("Backend Engineer", "Acme Corp", "Remote")
    fp2 = compute_fingerprint("  backend   engineer ", "ACME CORP", "remote")
    assert fp1 == fp2
    assert fp1 != compute_fingerprint("Frontend Engineer", "Acme Corp", "Remote")
