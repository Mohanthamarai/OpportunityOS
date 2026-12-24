from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CategoryMetricOut(BaseModel):
    slug: str
    name_en: str
    published_count: int


class CountryMetricOut(BaseModel):
    country_code: str
    count: int


class StatusCountOut(BaseModel):
    status: str
    count: int


class AdminOverviewOut(BaseModel):
    generated_at: datetime
    # Opportunities (candidates strictly separated from published!)
    published_opportunities: int
    unpublished_opportunities: int
    candidates_pending_review: int
    candidates_duplicate_suspect: int
    # Discovery
    total_sources: int
    enabled_sources: int
    healthy_sources: int
    degraded_sources: int
    unhealthy_sources: int
    open_circuits: int
    recent_runs_succeeded: int
    recent_runs_failed: int
    # Verification
    fields_pending: int
    fields_evidence_supported: int
    fields_verified: int
    fields_conflicting: int
    unresolved_source_conflicts: int
    # AI operations
    ai_runs_total: int
    ai_runs_succeeded: int
    ai_runs_failed: int
    ai_total_input_tokens: int | None = None
    ai_total_output_tokens: int | None = None
    ai_estimated_cost_usd: Decimal | None = None
    # User platform (aggregates only — zero PII)
    registered_users: int
    active_saved_or_tracked: int
    in_app_notifications_total: int
    in_app_notifications_unread: int


class AIOperationsOverviewOut(BaseModel):
    configured_provider: str
    configured_model: str | None = None
    api_key_configured: bool  # Boolean ONLY — never expose secret values
    pricing_configured: bool
    runs_total: int
    runs_succeeded: int
    runs_failed: int
    avg_latency_ms: float | None = None
    total_input_tokens: int | None = None
    total_output_tokens: int | None = None
    estimated_cost_usd: Decimal | None = None
    evidence_matched_count: int
    evidence_fabricated_rejected_count: int
    evidence_invalid_value_count: int
    classifications_uncertain_count: int
    classifications_with_invalid_slugs_count: int


class AIRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    candidate_id: str
    raw_snapshot_id: str
    provider: str
    model: str
    schema_version: str
    prompt_version: str
    status: str
    detected_language: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    estimated_cost_usd: Decimal | None = None
    retry_count: int
    error_code: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class AdminAnalyticsOut(BaseModel):
    generated_at: datetime
    by_category: list[CategoryMetricOut]
    by_country: list[CountryMetricOut]
    by_format: list[StatusCountOut]
    by_lifecycle: list[StatusCountOut]
    by_verification: list[StatusCountOut]
    ai_by_status: list[StatusCountOut]
    metric_notes: dict[str, str] = Field(default_factory=dict)


class AdminUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    display_name: str | None = None
    preferred_language: str
    role: str
    created_at: datetime


class AdminUserRoleUpdateIn(BaseModel):
    role: Literal["user", "auditor", "reviewer", "admin"]
    reason: str = Field(min_length=3, max_length=500)


class ComponentHealthOut(BaseModel):
    component: str
    status: Literal["healthy", "degraded", "unavailable", "unknown"]
    detail: str
    checked_at: datetime


class SystemHealthOut(BaseModel):
    overall_status: Literal["healthy", "degraded", "unavailable"]
    components: list[ComponentHealthOut]


class SourceCoverageRowOut(BaseModel):
    source_id: str
    source_name: str
    connector_key: str
    coverage_scope: str
    is_enabled: bool
    access_policy_approved: bool
    health_status: str
    freshness_status: Literal["fresh", "stale", "never_succeeded", "disabled_or_unapproved"]
    last_success_at: datetime | None = None
    last_attempted_at: datetime | None = None
    last_run_status: str | None = None
    last_run_items_fetched: int | None = None
    candidates_discovered: int
    historical_reference_candidates: int


class CategoryCoverageRowOut(BaseModel):
    category_slug: str
    category_name: str
    configured_approved_sources: int
    operational_fresh_sources: int
    published_verified_count: int
    historical_reference_count: int


class CoverageIntelligenceOut(BaseModel):
    generated_at: datetime
    freshness_window_hours: int
    # Six strictly separated coverage measurements
    configured_approved_sources: int
    operational_fresh_sources: int
    stale_sources: int
    discovered_candidates_total: int
    verified_fields_total: int
    published_verified_opportunities: int
    historical_reference_opportunities: int
    by_source: list[SourceCoverageRowOut]
    by_category: list[CategoryCoverageRowOut]
    metric_definitions: dict[str, str] = Field(default_factory=dict)


class AdminOpportunityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    canonical_slug: str
    title: str
    verification_status: str
    lifecycle_status: str
    is_published: bool
    version: int
    country_code: str | None = None
    deadline_at: datetime | None = None
    last_verified_at: datetime | None = None
    updated_at: datetime
