"""Job source registry and fake adapter tests."""

import pytest

from app.sources.base import FetchParams
from app.sources.fake import FakeJobSource
from app.sources.registry import JobSourceRegistry, build_default_registry


def test_default_registry_includes_all_sources() -> None:
    registry = build_default_registry()
    assert registry.has("fake")
    assert registry.has("linkedin")
    assert registry.has("indeed")
    assert registry.has("naukri")
    assert registry.has("wellfound")
    assert registry.has("yc")
    assert registry.has("career_site")
    assert "fake" in registry.keys()
    assert "linkedin" in registry.keys()
    assert "indeed" in registry.keys()
    assert "naukri" in registry.keys()
    assert "wellfound" in registry.keys()
    assert "yc" in registry.keys()
    assert "career_site" in registry.keys()
    assert isinstance(registry.get("fake"), FakeJobSource)


def test_registry_rejects_duplicate_and_unknown() -> None:
    registry = JobSourceRegistry()
    registry.register(FakeJobSource())
    with pytest.raises(ValueError):
        registry.register(FakeJobSource())
    with pytest.raises(KeyError):
        registry.get("ycombinator")


@pytest.mark.asyncio
async def test_fake_source_fetch_filters() -> None:
    source = FakeJobSource()
    all_jobs = await source.fetch()
    assert len(all_jobs) == 3

    filtered = await source.fetch(FetchParams(query="backend"))
    assert len(filtered) == 1
    assert filtered[0].source_job_id == "fake-001"

    limited = await source.fetch(FetchParams(limit=1))
    assert len(limited) == 1

    for job in all_jobs:
        assert job.raw_data is not None
        assert job.source == "fake"
