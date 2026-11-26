"""Application configuration via environment variables."""

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Job Intelligence Platform"
    app_env: str = "development"
    log_level: str = "INFO"

    database_url: str = (
        "postgresql+asyncpg://jobintel:jobintel@localhost:5432/jobintel"
    )

    # Prefer APIFY_API_TOKEN; accept legacy APIFY_TOKEN
    apify_api_token: str | None = Field(
        default=None,
        validation_alias=AliasChoices("APIFY_API_TOKEN", "APIFY_TOKEN", "apify_api_token"),
    )
    apify_base_url: str = "https://api.apify.com/v2"
    apify_timeout_seconds: float = 300.0
    apify_poll_interval_seconds: float = 2.0

    # Default: valig/linkedin-jobs-scraper (id RIGGeqD6RqKmlVoQU)
    apify_linkedin_actor_id: str = Field(
        default="RIGGeqD6RqKmlVoQU",
        validation_alias=AliasChoices(
            "APIFY_LINKEDIN_ACTOR_ID",
            "apify_linkedin_actor_id",
        ),
    )

    # Default: curious_coder/indeed-scraper (id qA8rz8tR61HdkfTBL)
    apify_indeed_actor_id: str = Field(
        default="qA8rz8tR61HdkfTBL",
        validation_alias=AliasChoices(
            "APIFY_INDEED_ACTOR_ID",
            "apify_indeed_actor_id",
        ),
    )

    # Default: valig/naukri-jobs-scraper (id U5tcRMY1heBYd1FYF)
    apify_naukri_actor_id: str = Field(
        default="U5tcRMY1heBYd1FYF",
        validation_alias=AliasChoices(
            "APIFY_NAUKRI_ACTOR_ID",
            "apify_naukri_actor_id",
        ),
    )

    # Default: memo23/wellfound-jobs-scraper (id oGFhzk8YVoybcknKC)
    apify_wellfound_actor_id: str = Field(
        default="oGFhzk8YVoybcknKC",
        validation_alias=AliasChoices(
            "APIFY_WELLFOUND_ACTOR_ID",
            "apify_wellfound_actor_id",
        ),
    )

    # Default: memo23/y-combinator-scraper (id SrIfcdrKs6VJr7M8W)
    apify_yc_actor_id: str = Field(
        default="SrIfcdrKs6VJr7M8W",
        validation_alias=AliasChoices(
            "APIFY_YC_ACTOR_ID",
            "apify_yc_actor_id",
        ),
    )

    # Default: fantastic-jobs/career-site-job-listing-api (id s3dtSTZSZWFtAVLn5)
    apify_career_site_actor_id: str = Field(
        default="s3dtSTZSZWFtAVLn5",
        validation_alias=AliasChoices(
            "APIFY_CAREER_SITE_ACTOR_ID",
            "apify_career_site_actor_id",
        ),
    )

    # No auth yet: all profile/discovery data belongs to this single local user.
    default_user_email: str = "local@jobintel.local"

    redis_url: str | None = "redis://localhost:6379/0"

    @property
    def apify_token(self) -> str | None:
        """Backward-compatible alias used by older call sites."""
        return self.apify_api_token

    @property
    def is_development(self) -> bool:
        return self.app_env.lower() in {"development", "dev", "local", "test"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
