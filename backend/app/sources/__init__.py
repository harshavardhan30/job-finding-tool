"""Job source adapters."""

from app.sources.base import FetchParams, JobSource
from app.sources.career_site import CareerSiteJobSource
from app.sources.indeed import IndeedJobSource
from app.sources.linkedin import LinkedInJobSource
from app.sources.naukri import NaukriJobSource
from app.sources.registry import JobSourceRegistry, build_default_registry
from app.sources.wellfound import WellfoundJobSource
from app.sources.yc import YCJobSource

__all__ = [
    "CareerSiteJobSource",
    "FetchParams",
    "IndeedJobSource",
    "JobSource",
    "JobSourceRegistry",
    "LinkedInJobSource",
    "NaukriJobSource",
    "WellfoundJobSource",
    "YCJobSource",
    "build_default_registry",
]
