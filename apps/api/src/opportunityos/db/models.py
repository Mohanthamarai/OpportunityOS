from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from opportunityos.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now

VERIFICATION_STATUSES = ("unverified", "pending_review", "verified", "rejected", "conflicting")
LIFECYCLE_STATUSES = (
    "draft",
    "upcoming",
    "open",
    "closing_soon",
    "closed",
    "completed",
    "postponed",
    "cancelled",
    "withdrawn",
    "archived",
    "unknown",
)
OPPORTUNITY_FORMATS = ("online", "in_person", "hybrid")
PERMISSION_STATUSES = ("official_api", "rss_public", "permitted", "pending", "blocked")
CONNECTOR_TYPES = ("api", "rss", "html", "playwright", "manual")
TRUST_TIERS = ("official", "verified_partner", "known", "unrated")
USER_ROLES = ("user", "auditor", "reviewer", "admin")
SOURCE_AUTHORITY_CLASSES = (
    "official_organizer",
    "official_government",
    "official_institution",
    "official_funder",
    "secondary_aggregator",
    "community_submitted",
    "unknown",
)
USER_PERSONAS = (
    "student",
    "graduate",
    "researcher",
    "professional",
    "founder",
    "developer",
    "other",
)
TRACK_STATUSES = (
    "interested",
    "saved",
    "preparing",
    "applying",
    "submitted",
    "applied",
    "shortlisted",
    "interview",
    "selected",
    "won",
    "rejected",
    "withdrawn",
    "archived",
)
NOTIFICATION_TYPES = (
    "saved_search_match",
    "deadline_upcoming",
    "deadline_changed",
    "postponed_or_cancelled",
    "opportunity_updated",
    "application_reminder",
    "tracker_milestone",
)
DELIVERY_STATUSES = ("in_app_delivered", "pending", "failed")
REMINDER_STATUSES = ("scheduled", "delivered", "cancelled")


class Category(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "categories"

    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    labels_i18n: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    opportunities: Mapped[list["Opportunity"]] = relationship(back_populates="category")


class Organization(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    trust_tier: Mapped[str] = mapped_column(String(32), default="unrated", nullable=False)

    __table_args__ = (
        CheckConstraint(
            "trust_tier IN ('official', 'verified_partner', 'known', 'unrated')",
            name="ck_organizations_trust_tier",
        ),
    )


class Source(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "sources"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    connector_type: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    permission_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    permission_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    robots_policy_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    default_category_slug: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("categories.slug", ondelete="SET NULL"), nullable=True
    )
    poll_interval_minutes: Mapped[int] = mapped_column(Integer, default=360, nullable=False)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    auto_publish_allowed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    connector_key: Mapped[str] = mapped_column(String(64), default="generic", nullable=False)
    connector_version: Mapped[str] = mapped_column(String(32), default="0.1.0", nullable=False)
    auth_method: Mapped[str] = mapped_column(String(32), default="none", nullable=False)
    auth_env_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    access_policy_approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    coverage_scope: Mapped[str] = mapped_column(String(64), default="global", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    circuit_state: Mapped[str] = mapped_column(String(16), default="closed", nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_modified_header: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cursor_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_authority_class: Mapped[str] = mapped_column(
        String(32), default="unknown", nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "connector_type IN ('api', 'rss', 'html', 'playwright', 'manual')",
            name="ck_sources_connector_type",
        ),
        CheckConstraint(
            "permission_status IN ('official_api', 'rss_public', 'permitted', 'pending', 'blocked')",
            name="ck_sources_permission_status",
        ),
        CheckConstraint(
            "auth_method IN ('none', 'api_key_header', 'api_key_query', 'bearer_env', 'oauth2_env')",
            name="ck_sources_auth_method",
        ),
        CheckConstraint(
            "health_status IN ('unknown', 'healthy', 'degraded', 'unhealthy')",
            name="ck_sources_health_status",
        ),
        CheckConstraint(
            "circuit_state IN ('closed', 'open', 'half_open')",
            name="ck_sources_circuit_state",
        ),
        CheckConstraint(
            "is_enabled = FALSE OR (access_policy_approved = TRUE AND permission_status IN ('official_api', 'rss_public', 'permitted'))",
            name="ck_sources_enabled_requires_approved_policy",
        ),
    )


class SourceRun(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "source_runs"

    source_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    connector_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    items_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_new: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_unchanged: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_conflicting: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_flagged: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    http_requests: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_source_runs_status",
        ),
    )


class RawSnapshot(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "raw_snapshots"

    source_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_run_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("source_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    connector_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    response_headers_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_compressed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_modified_header: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_language_tag: Mapped[str | None] = mapped_column(String(35), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "canonical_url",
            "content_hash",
            name="uq_raw_snapshot_source_url_hash",
        ),
    )


class Opportunity(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "opportunities"

    category_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    organization_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    canonical_slug: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language_code: Mapped[str] = mapped_column(String(35), default="en", nullable=False)

    format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Host/event location ONLY. Applicant eligibility is stored in opportunity_eligibility_countries.
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)
    region: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_global: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Unknown temporal fields MUST remain NULL
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    original_deadline_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    timezone_hint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Unknown reward/funding/fee fields MUST remain NULL (0.00 = explicitly free)
    reward_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    reward_amount_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    reward_amount_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    reward_interval: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reward_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    reward_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    fee_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    eligibility_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_external_status: Mapped[str | None] = mapped_column(String(64), nullable=True)

    application_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    official_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Strictly separated verification vs lifecycle status
    verification_status: Mapped[str] = mapped_column(
        String(32), default="unverified", nullable=False, index=True
    )
    lifecycle_status: Mapped[str] = mapped_column(
        String(32), default="draft", nullable=False, index=True
    )
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    published_by_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    publication_policy_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    approved_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Postgres tsvector column (nullable for SQLite unit tests)
    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR().with_variant(Text, "sqlite"), nullable=True
    )

    category: Mapped[Category] = relationship(back_populates="opportunities")
    organization: Mapped[Organization | None] = relationship()
    sources: Mapped[list["OpportunitySource"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    evidences: Mapped[list["FieldEvidence"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    translations: Mapped[list["OpportunityTranslation"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    eligibility_countries: Mapped[list["OpportunityEligibilityCountry"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "is_published = FALSE OR verification_status = 'verified'",
            name="ck_opportunities_publish_requires_verified",
        ),
        CheckConstraint(
            "verification_status IN ('unverified', 'pending_review', 'verified', 'rejected', 'conflicting')",
            name="ck_opportunities_verification_status",
        ),
        CheckConstraint(
            "lifecycle_status IN ('draft', 'upcoming', 'open', 'closing_soon', 'closed', 'completed', 'postponed', 'cancelled', 'withdrawn', 'archived', 'unknown')",
            name="ck_opportunities_lifecycle_status",
        ),
        CheckConstraint(
            "format IS NULL OR format IN ('online', 'in_person', 'hybrid')",
            name="ck_opportunities_format",
        ),
        CheckConstraint(
            "fee_amount IS NULL OR fee_amount >= 0",
            name="ck_opportunities_fee_amount_non_negative",
        ),
        CheckConstraint(
            "fee_currency IS NULL OR (length(fee_currency) = 3 AND fee_currency = upper(fee_currency))",
            name="ck_opportunities_fee_currency_format",
        ),
        CheckConstraint(
            "fee_amount IS NULL OR fee_amount = 0 OR fee_currency IS NOT NULL",
            name="ck_opportunities_positive_fee_requires_currency",
        ),
        Index(
            "ix_opportunities_public_active_deadline",
            "is_published",
            "lifecycle_status",
            "deadline_at",
        ),
    )


class OpportunityEligibilityCountry(Base, UUIDPrimaryKeyMixin):
    """Applicant country eligibility rules.

    Distinct from ``opportunities.country_code``, which represents host/event location.
    """

    __tablename__ = "opportunity_eligibility_countries"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(16), nullable=False)

    opportunity: Mapped[Opportunity] = relationship(back_populates="eligibility_countries")

    __table_args__ = (
        UniqueConstraint("opportunity_id", "country_code", name="uq_opp_eligibility_country"),
        CheckConstraint(
            "rule_type IN ('included', 'excluded')",
            name="ck_opp_eligibility_rule_type",
        ),
        CheckConstraint(
            "length(country_code) = 2 AND country_code = upper(country_code)",
            name="ck_opp_eligibility_country_code_format",
        ),
        Index(
            "ix_opp_eligibility_country_rule_opp",
            "country_code",
            "rule_type",
            "opportunity_id",
        ),
    )


class OpportunityTranslation(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "opportunity_translations"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    language_code: Mapped[str] = mapped_column(String(35), nullable=False)
    source_language_tag: Mapped[str | None] = mapped_column(String(35), nullable=True)
    source_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    eligibility_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    reward_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    translation_source: Mapped[str] = mapped_column(String(32), nullable=False)
    is_stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR().with_variant(Text, "sqlite"), nullable=True
    )

    opportunity: Mapped[Opportunity] = relationship(back_populates="translations")

    __table_args__ = (
        UniqueConstraint("opportunity_id", "language_code", name="uq_opp_translation_lang"),
        CheckConstraint(
            "translation_source IN ('official', 'human', 'ai_reviewed', 'ai_unreviewed')",
            name="ck_opp_translation_source",
        ),
    )


class OpportunitySource(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "opportunity_sources"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    opportunity: Mapped[Opportunity] = relationship(back_populates="sources")

    __table_args__ = (
        UniqueConstraint("opportunity_id", "original_url", name="uq_opp_source_original_url"),
        UniqueConstraint("source_id", "external_id", name="uq_opp_source_external_id"),
    )


class FieldEvidence(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "field_evidences"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    extracted_value_json: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_snippet: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    verified_by_human: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    opportunity: Mapped[Opportunity] = relationship(back_populates="evidences")


class DedupCluster(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "dedup_clusters"

    primary_opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    match_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    similarity_score: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="suspected", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('suspected', 'confirmed_duplicate', 'not_duplicate')",
            name="ck_dedup_clusters_status",
        ),
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(35), default="en", nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="user", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint("role IN ('user', 'auditor', 'reviewer', 'admin')", name="ck_users_role"),
    )


class ReviewTask(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "review_tasks"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assigned_to: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False, index=True)
    payload_diff: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'in_review', 'approved', 'rejected', 'merged')",
            name="ck_review_tasks_status",
        ),
    )


class UserTrackedOpportunity(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "user_tracked_opportunities"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    track_status: Mapped[str] = mapped_column(String(32), default="saved", nullable=False)
    personal_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    personal_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    application_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "opportunity_id", name="uq_user_tracked_opp"),
        CheckConstraint(
            "track_status IN ('interested', 'saved', 'preparing', 'applying', 'submitted', 'applied', 'shortlisted', 'interview', 'selected', 'won', 'rejected', 'withdrawn', 'archived')",
            name="ck_user_tracked_status",
        ),
    )


class SavedSearch(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "saved_searches"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    filter_query: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    notify_frequency: Mapped[str] = mapped_column(String(16), default="off", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "notify_frequency IN ('off', 'daily', 'weekly')",
            name="ck_saved_searches_notify_frequency",
        ),
    )


class AuditLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "audit_logs"

    actor_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    before_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class Subcategory(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "subcategories"

    category_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("categories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(String(120), nullable=False)
    labels_i18n: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class OpportunityCategory(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "opportunity_categories"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    subcategory_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("subcategories.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("opportunity_id", "category_id", name="uq_opp_category_pair"),
    )


class SourceCategory(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "source_categories"

    source_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("categories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    __table_args__ = (UniqueConstraint("source_id", "category_id", name="uq_source_category_pair"),)


class SourceItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Stable external identity record for idempotent ingestion per source."""

    __tablename__ = "source_items"

    source_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    latest_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    linked_opportunity_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_source_items_source_external_id"),
    )


class OpportunityCandidate(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Staging table for newly ingested candidates (never published directly)."""

    __tablename__ = "opportunity_candidates"

    source_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_item_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("source_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    raw_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    organizer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    official_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    application_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_slugs_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    language_code: Mapped[str] = mapped_column(String(35), default="en", nullable=False)
    format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    region: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_global: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    original_deadline_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    timezone_hint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    reward_amount_min: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    reward_amount_max: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    reward_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    reward_interval: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reward_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    fee_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    eligibility_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_external_status: Mapped[str | None] = mapped_column(String(64), nullable=True)

    connector_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw_metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Hard staging state: ALWAYS starts unpublished and pending verification
    status: Mapped[str] = mapped_column(
        String(32), default="pending_review", nullable=False, index=True
    )
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duplicate_of_opportunity_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint("is_published = FALSE", name="ck_candidates_never_published"),
        CheckConstraint(
            "status IN ('pending_review', 'duplicate_suspect', 'linked_existing', 'approved', 'rejected')",
            name="ck_candidates_status",
        ),
    )


class OpportunityVersion(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "opportunity_versions"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    changed_fields_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    raw_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    change_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("opportunity_id", "version_number", name="uq_opp_version_number"),
    )


class MergeHistory(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "merge_history"

    primary_opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    merged_opportunity_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
    )
    candidate_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunity_candidates.id", ondelete="SET NULL"),
        nullable=True,
    )
    decided_by_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class IngestionError(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "ingestion_errors"

    source_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_run_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("source_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    error_code: Mapped[str] = mapped_column(String(64), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    target_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_retryable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AIExtractionRun(Base, UUIDPrimaryKeyMixin):
    """Execution ledger for provider-independent AI extraction runs."""

    __tablename__ = "ai_extraction_runs"

    candidate_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunity_candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_snapshot_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")

    detected_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    extraction_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "candidate_id",
            "raw_snapshot_id",
            "schema_version",
            "prompt_version",
            name="uq_ai_run_idempotent",
        ),
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ck_ai_extraction_runs_status",
        ),
    )


class ExtractionProposal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Untrusted structured extraction proposal awaiting human review.

    HARD GUARANTEES:
      - `is_verified` is always FALSE (AI confidence is NOT verification).
      - `is_published` is always FALSE (AI output NEVER auto-publishes).
      - Original source snapshots and candidate content are never overwritten.
    """

    __tablename__ = "extraction_proposals"

    run_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("ai_extraction_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    candidate_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunity_candidates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_snapshot_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    extracted_fields_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    original_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    language_uncertain: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    translated_summary_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    validation_warnings_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    validation_status: Mapped[str] = mapped_column(
        String(32), default="pending_review", nullable=False
    )
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        CheckConstraint("is_verified = FALSE", name="ck_extraction_proposals_never_verified"),
        CheckConstraint("is_published = FALSE", name="ck_extraction_proposals_never_published"),
        CheckConstraint(
            "validation_status IN ('pending_review', 'valid_with_warnings', 'rejected')",
            name="ck_extraction_proposals_validation_status",
        ),
    )


class ProposalFieldEvidence(Base, UUIDPrimaryKeyMixin):
    """Per-field evidence record checked against the immutable raw snapshot."""

    __tablename__ = "proposal_field_evidences"

    proposal_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("extraction_proposals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_snapshot_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    extracted_value_json: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    match_start_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_end_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extraction_model: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    evidence_validation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint("is_verified = FALSE", name="ck_proposal_evidences_never_verified"),
        CheckConstraint(
            "evidence_validation_status IN ('matched', 'fabricated_rejected', 'missing_evidence', 'invalid_value')",
            name="ck_proposal_evidences_status",
        ),
    )


class ClassificationProposal(Base, UUIDPrimaryKeyMixin):
    """Multi-category AI classification proposal validated against canonical taxonomy."""

    __tablename__ = "classification_proposals"

    proposal_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("extraction_proposals.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    primary_category_slug: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("categories.slug", ondelete="SET NULL"),
        nullable=True,
    )
    suggested_category_slugs_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    rejected_invalid_slugs_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    subcategory_suggestions_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    original_source_classification: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending_review", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_review', 'uncertain', 'rejected')",
            name="ck_classification_proposals_status",
        ),
    )


class FieldVerificationState(Base, UUIDPrimaryKeyMixin):
    """Per-field verification state separating evidence support from human verification."""

    __tablename__ = "field_verification_states"

    opportunity_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    candidate_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunity_candidates.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    proposed_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("proposal_field_evidences.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    reviewer_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'evidence_supported', 'verified', 'rejected', 'conflicting', 'outdated', 'not_specified')",
            name="ck_field_verification_status",
        ),
    )


class SourceChangeEvent(Base, UUIDPrimaryKeyMixin):
    """Immutable log of detected changes between source snapshots."""

    __tablename__ = "source_change_events"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    change_type: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    old_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    new_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    review_status: Mapped[str] = mapped_column(String(32), default="pending_review", nullable=False)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "change_type IN ('value_changed', 'deadline_changed', 'cancellation_signal', 'postponement_signal', 'source_removed', 'link_changed')",
            name="ck_source_change_type",
        ),
        CheckConstraint(
            "review_status IN ('pending_review', 'accepted', 'dismissed', 'conflict')",
            name="ck_source_change_review_status",
        ),
    )


class PublicationDecision(Base, UUIDPrimaryKeyMixin):
    """Explicit immutable audit ledger for publish, unpublish, and withdraw actions."""

    __tablename__ = "publication_decisions"

    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    approved_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "action IN ('publish', 'unpublish', 'withdraw')",
            name="ck_publication_decisions_action",
        ),
    )


class UserProfile(Base):
    """Private user persona and discovery preferences (1:1 with users)."""

    __tablename__ = "user_profiles"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    persona: Mapped[str | None] = mapped_column(String(32), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    preferred_regions_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    education_level: Mapped[str | None] = mapped_column(String(64), nullable=True)
    field_of_study: Mapped[str | None] = mapped_column(String(120), nullable=True)
    skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    interests_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    preferred_categories_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    preferred_formats_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    experience_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    preferred_languages_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "persona IS NULL OR persona IN ('student', 'graduate', 'researcher', 'professional', 'founder', 'developer', 'other')",
            name="ck_user_profiles_persona",
        ),
    )


class OpportunityCollection(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """User-owned custom collection of saved opportunities."""

    __tablename__ = "opportunity_collections"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_opportunity_collections_user_name"),
    )


class CollectionItem(Base, UUIDPrimaryKeyMixin):
    """Membership linking an opportunity to a user-owned collection."""

    __tablename__ = "collection_items"

    collection_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunity_collections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "collection_id", "opportunity_id", name="uq_collection_items_collection_opp"
        ),
    )


class ApplicationStatusHistory(Base, UUIDPrimaryKeyMixin):
    """Immutable transition log for a user's tracked application status."""

    __tablename__ = "application_status_history"

    tracked_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("user_tracked_opportunities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class Notification(Base, UUIDPrimaryKeyMixin):
    """In-app notification ledger with per-user deduplication key."""

    __tablename__ = "notifications"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    notification_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False)
    delivery_status: Mapped[str] = mapped_column(
        String(32), default="in_app_delivered", nullable=False
    )
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "dedup_key", name="uq_notifications_user_dedup_key"),
        CheckConstraint(
            "notification_type IN ('saved_search_match', 'deadline_upcoming', 'deadline_changed', 'postponed_or_cancelled', 'opportunity_updated', 'application_reminder', 'tracker_milestone')",
            name="ck_notifications_type",
        ),
        CheckConstraint(
            "delivery_status IN ('in_app_delivered', 'pending', 'failed')",
            name="ck_notifications_delivery_status",
        ),
    )


class NotificationPreference(Base):
    """Per-user notification delivery and alert preferences."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    in_app_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    saved_search_alerts: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    deadline_reminders: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reminder_days_before: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class ReminderSchedule(Base, UUIDPrimaryKeyMixin):
    """User-scheduled personal reminder linked optionally to an opportunity."""

    __tablename__ = "reminder_schedules"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    opportunity_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone_hint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="scheduled", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'delivered', 'cancelled')",
            name="ck_reminder_schedules_status",
        ),
    )


class OrganizerAccount(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Organizer identity record — strictly separate from opportunity fact verification."""

    __tablename__ = "organizer_accounts"

    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    organization_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
    )
    organization_name: Mapped[str] = mapped_column(String(255), nullable=False)
    official_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    identity_status: Mapped[str] = mapped_column(
        String(32), default="unverified", nullable=False, index=True
    )
    verified_by_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "identity_status IN ('unverified', 'domain_verified', 'manually_verified', 'suspended')",
            name="ck_organizer_accounts_identity_status",
        ),
    )


class OrganizerSubmission(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Untrusted organizer intake record. NEVER publishes directly."""

    __tablename__ = "organizer_submissions"

    organizer_account_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("organizer_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    submitted_by_user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    official_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    application_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    category_slugs_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    source_language_tag: Mapped[str | None] = mapped_column(String(35), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    original_deadline_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="submitted", nullable=False, index=True)
    converted_candidate_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("opportunity_candidates.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'submitted', 'under_review', 'converted_to_candidate', 'rejected', 'spam')",
            name="ck_organizer_submissions_status",
        ),
        Index(
            "uq_org_sub_active_dup",
            "organizer_account_id",
            "canonical_url",
            "payload_hash",
            unique=True,
            postgresql_where=text(
                "status IN ('draft', 'submitted', 'under_review', 'converted_to_candidate')"
            ),
            sqlite_where=text(
                "status IN ('draft', 'submitted', 'under_review', 'converted_to_candidate')"
            ),
        ),
    )
