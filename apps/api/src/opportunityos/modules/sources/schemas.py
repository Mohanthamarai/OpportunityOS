from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SourceCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    connector_type: Literal["api", "rss", "html", "playwright", "manual"]
    connector_key: str = Field(min_length=2, max_length=64)
    base_url: str = Field(min_length=8)
    permission_status: Literal["official_api", "rss_public", "permitted", "pending", "blocked"] = (
        "pending"
    )
    permission_notes: str | None = None
    access_policy_approved: bool = False
    auth_method: Literal["none", "api_key_header", "api_key_query", "bearer_env", "oauth2_env"] = (
        "none"
    )
    auth_env_key: str | None = None
    coverage_scope: str = "global"
    priority: int = Field(default=100, ge=1, le=1000)
    poll_interval_minutes: int = Field(default=360, ge=1)
    rate_limit_per_minute: int = Field(default=10, ge=1)
    is_enabled: bool = False
    config_json: dict = Field(default_factory=dict)
    category_ids: list[str] = Field(default_factory=list)


class SourceApproveIn(BaseModel):
    permission_status: Literal["official_api", "rss_public", "permitted"]
    permission_notes: str | None = None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    connector_type: str
    connector_key: str
    connector_version: str
    base_url: str
    permission_status: str
    permission_notes: str | None = None
    access_policy_approved: bool
    auth_method: str
    auth_env_key: str | None = None
    coverage_scope: str
    priority: int
    poll_interval_minutes: int
    rate_limit_per_minute: int
    is_enabled: bool
    health_status: str
    circuit_state: str
    consecutive_failures: int
    last_success_at: datetime | None = None
    last_error_at: datetime | None = None
    last_attempted_at: datetime | None = None
    next_run_at: datetime | None = None
    backoff_until: datetime | None = None
    last_error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class SourceRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_id: str
    status: str
    connector_version: str | None = None
    items_fetched: int
    items_new: int
    items_updated: int
    items_unchanged: int
    items_conflicting: int
    items_flagged: int
    http_requests: int
    duration_ms: int | None = None
    error_code: str | None = None
    error_summary: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class IngestionErrorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_id: str
    source_run_id: str | None = None
    error_code: str
    stage: str
    message: str
    target_url: str | None = None
    is_retryable: bool
    created_at: datetime


class SourceHealthSummaryOut(BaseModel):
    total_sources: int
    enabled_sources: int
    approved_sources: int
    open_circuits: int
    degraded_sources: int
    unhealthy_sources: int


class CandidateCountsOut(BaseModel):
    total: int
    by_status: dict[str, int]
    published_count: int = 0  # Guaranteed 0 in staging table


class TriggerFetchOut(BaseModel):
    queued: bool
    source_id: str
    task_id: str | None = None
    detail: str
