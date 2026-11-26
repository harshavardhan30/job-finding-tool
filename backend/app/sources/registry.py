"""Registry of job source adapters by key."""

from app.sources.base import JobSource
from app.sources.career_site import CareerSiteJobSource
from app.sources.fake import FakeJobSource
from app.sources.indeed import IndeedJobSource
from app.sources.linkedin import LinkedInJobSource
from app.sources.naukri import NaukriJobSource
from app.sources.wellfound import WellfoundJobSource
from app.sources.yc import YCJobSource


class JobSourceRegistry:
    def __init__(self) -> None:
        self._sources: dict[str, JobSource] = {}

    def register(self, source: JobSource) -> None:
        if source.key in self._sources:
            raise ValueError(f"Source already registered: {source.key}")
        self._sources[source.key] = source

    def get(self, key: str) -> JobSource:
        try:
            return self._sources[key]
        except KeyError as exc:
            raise KeyError(f"Unknown job source: {key}") from exc

    def has(self, key: str) -> bool:
        return key in self._sources

    def keys(self) -> list[str]:
        return sorted(self._sources.keys())

    def all(self) -> list[JobSource]:
        return [self._sources[k] for k in self.keys()]


def build_default_registry() -> JobSourceRegistry:
    registry = JobSourceRegistry()
    registry.register(FakeJobSource())
    registry.register(LinkedInJobSource())
    registry.register(IndeedJobSource())
    registry.register(NaukriJobSource())
    registry.register(WellfoundJobSource())
    registry.register(YCJobSource())
    registry.register(CareerSiteJobSource())
    return registry
