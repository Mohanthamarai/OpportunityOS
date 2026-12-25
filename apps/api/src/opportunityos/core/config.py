from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "OpportunityOS"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    app_log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/opportunityos"
    database_echo: bool = False

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str | None = None
    # Explicit dev/test-only opt-in; production/staging MUST use Redis and fail closed if unavailable.
    allow_in_memory_rate_limiter: bool = False
    redis_pool_max_connections: int = 20

    # Organizer submission token-bucket parameters (burst capacity + sustained refill rate per minute).
    # Note: these are token-bucket limits, NOT strict fixed-window hourly quotas.
    organizer_sub_user_burst: int = 5
    organizer_sub_user_rpm: int = 1
    organizer_sub_ip_burst: int = 20
    organizer_sub_ip_rpm: int = 1

    # Reverse-proxy IP addresses allowed to supply X-Forwarded-For (empty = use direct peer only).
    trusted_proxy_ips: list[str] = Field(default_factory=list)

    # Snapshot storage backend (use "s3" with Cloudflare R2 / S3 in production).
    snapshot_storage_backend: Literal["local", "s3"] = "local"
    snapshot_local_dir: str = ".data/snapshots"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_region: str = "auto"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None

    supabase_url: str | None = None
    supabase_publishable_key: str | None = None
    supabase_jwt_secret: str | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_issuer: str | None = None
    supabase_jwks_url: str | None = None
    supabase_jwt_algorithm: Literal["auto", "HS256", "ES256", "RS256"] = "auto"
    supabase_jwks_cache_ttl_seconds: int = 300

    crawler_user_agent: str = "OpportunityOSBot/0.1 (+https://opportunityos.example/bot)"
    crawler_default_timeout_seconds: int = 20
    crawler_respect_robots_txt: bool = True

    ai_provider: str = "disabled"
    ai_model: str | None = None
    ai_api_key: str | None = None
    ai_base_url: str | None = None
    ai_timeout_seconds: float = 45.0
    ai_max_retries: int = 2
    ai_max_concurrency: int = 4
    ai_input_cost_per_1m_usd: float | None = None
    ai_output_cost_per_1m_usd: float | None = None

    @model_validator(mode="after")
    def validate_rate_limiter_policy(self) -> "Settings":
        if self.app_env in {"production", "staging"} and self.allow_in_memory_rate_limiter:
            raise ValueError(
                "allow_in_memory_rate_limiter=True is forbidden in production and staging; "
                "configure Redis for distributed rate limiting."
            )
        if self.app_env == "production" and "*" in self.cors_origins:
            raise ValueError("Wildcard CORS origin '*' is forbidden in production.")
        if self.snapshot_storage_backend == "s3" and not (
            self.s3_bucket and self.s3_bucket.strip()
        ):
            raise ValueError("s3_bucket must be configured when snapshot_storage_backend='s3'.")
        return self

    @property
    def resolved_jwt_issuer(self) -> str | None:
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer.rstrip("/")
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
