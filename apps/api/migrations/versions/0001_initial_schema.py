"""Initial schema for OpportunityOS.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-24
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "categories",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("name_en", sa.String(120), nullable=False),
        sa.Column("description_en", sa.Text(), nullable=True),
        sa.Column("labels_i18n", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_categories_slug", "categories", ["slug"], unique=True)

    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.String(255), nullable=False, unique=True),
        sa.Column("website_url", sa.Text(), nullable=True),
        sa.Column("domain", sa.String(255), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("trust_tier", sa.String(32), nullable=False, server_default="unrated"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "trust_tier IN ('official', 'verified_partner', 'known', 'unrated')",
            name="ck_organizations_trust_tier",
        ),
    )
    op.create_index("ix_organizations_domain", "organizations", ["domain"])

    op.create_table(
        "sources",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("connector_type", sa.String(32), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("permission_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("permission_notes", sa.Text(), nullable=True),
        sa.Column("robots_policy_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "default_category_slug",
            sa.String(64),
            sa.ForeignKey("categories.slug", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("poll_interval_minutes", sa.Integer(), nullable=False, server_default="360"),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("auto_publish_allowed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("config_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "connector_type IN ('api', 'rss', 'html', 'playwright', 'manual')",
            name="ck_sources_connector_type",
        ),
        sa.CheckConstraint(
            "permission_status IN ('official_api', 'rss_public', 'permitted', 'pending', 'blocked')",
            name="ck_sources_permission_status",
        ),
    )

    op.create_table(
        "source_runs",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="running"),
        sa.Column("items_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_new", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("items_flagged", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_source_runs_status",
        ),
    )
    op.create_index("ix_source_runs_source_id", "source_runs", ["source_id"])

    op.create_table(
        "raw_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "source_run_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("source_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("storage_uri", sa.Text(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("etag", sa.String(255), nullable=True),
        sa.Column("last_modified_header", sa.String(255), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_raw_snapshots_source_run_id", "raw_snapshots", ["source_run_id"])
    op.create_index("ix_raw_snapshots_canonical_url", "raw_snapshots", ["canonical_url"])
    op.create_index("ix_raw_snapshots_content_hash", "raw_snapshots", ["content_hash"])

    op.create_table(
        "opportunities",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("categories.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("organizations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("canonical_slug", sa.String(255), nullable=False, unique=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("language_code", sa.String(12), nullable=False, server_default="en"),
        sa.Column("format", sa.String(32), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("region", sa.String(120), nullable=True),
        sa.Column("city", sa.String(120), nullable=True),
        sa.Column("is_global", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("timezone_hint", sa.String(64), nullable=True),
        sa.Column("reward_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("reward_currency", sa.String(3), nullable=True),
        sa.Column("reward_summary", sa.Text(), nullable=True),
        sa.Column("eligibility_summary", sa.Text(), nullable=True),
        sa.Column("application_url", sa.Text(), nullable=True),
        sa.Column("official_url", sa.Text(), nullable=True),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="unverified"),
        sa.Column("lifecycle_status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("confidence_score", sa.Numeric(4, 3), nullable=True),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "is_published = FALSE OR verification_status = 'verified'",
            name="ck_opportunities_publish_requires_verified",
        ),
        sa.CheckConstraint(
            "verification_status IN ('unverified', 'pending_review', 'verified', 'rejected', 'conflicting')",
            name="ck_opportunities_verification_status",
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ('draft', 'upcoming', 'open', 'closing_soon', 'closed', 'archived', 'cancelled')",
            name="ck_opportunities_lifecycle_status",
        ),
        sa.CheckConstraint(
            "format IS NULL OR format IN ('online', 'in_person', 'hybrid')",
            name="ck_opportunities_format",
        ),
    )
    op.create_index("ix_opportunities_category_id", "opportunities", ["category_id"])
    op.create_index("ix_opportunities_organization_id", "opportunities", ["organization_id"])
    op.create_index("ix_opportunities_country_code", "opportunities", ["country_code"])
    op.create_index("ix_opportunities_deadline_at", "opportunities", ["deadline_at"])
    op.create_index("ix_opportunities_verification_status", "opportunities", ["verification_status"])
    op.create_index("ix_opportunities_lifecycle_status", "opportunities", ["lifecycle_status"])
    op.create_index("ix_opportunities_is_published", "opportunities", ["is_published"])
    op.create_index(
        "ix_opportunities_public_active_deadline",
        "opportunities",
        ["is_published", "lifecycle_status", "deadline_at"],
    )
    op.execute("CREATE INDEX ix_opportunities_search_vector ON opportunities USING GIN (search_vector)")
    op.execute("CREATE INDEX ix_opportunities_title_trgm ON opportunities USING GIN (title gin_trgm_ops)")

    op.create_table(
        "opportunity_translations",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("language_code", sa.String(12), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("translation_source", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("opportunity_id", "language_code", name="uq_opp_translation_lang"),
        sa.CheckConstraint(
            "translation_source IN ('official', 'human', 'ai_reviewed', 'ai_unreviewed')",
            name="ck_opp_translation_source",
        ),
    )

    op.create_table(
        "opportunity_sources",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("original_url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("opportunity_id", "original_url", name="uq_opp_source_original_url"),
    )
    op.create_index("ix_opportunity_sources_opportunity_id", "opportunity_sources", ["opportunity_id"])
    op.create_index("ix_opportunity_sources_canonical_url", "opportunity_sources", ["canonical_url"])

    op.create_table(
        "field_evidences",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("field_name", sa.String(120), nullable=False),
        sa.Column("extracted_value_json", sa.Text(), nullable=False),
        sa.Column("evidence_snippet", sa.Text(), nullable=False),
        sa.Column("extraction_method", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(120), nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("verified_by_human", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_field_evidences_opportunity_id", "field_evidences", ["opportunity_id"])

    op.create_table(
        "dedup_clusters",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "primary_opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "candidate_opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("match_reason", sa.String(64), nullable=False),
        sa.Column("similarity_score", sa.Numeric(4, 3), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="suspected"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('suspected', 'confirmed_duplicate', 'not_duplicate')",
            name="ck_dedup_clusters_status",
        ),
    )

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("display_name", sa.String(120), nullable=True),
        sa.Column("preferred_language", sa.String(12), nullable=False, server_default="en"),
        sa.Column("role", sa.String(32), nullable=False, server_default="user"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'reviewer', 'admin')", name="ck_users_role"),
    )

    op.create_table(
        "review_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "assigned_to",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.Column("payload_diff", sa.JSON(), nullable=True),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'in_review', 'approved', 'rejected', 'merged')",
            name="ck_review_tasks_status",
        ),
    )
    op.create_index("ix_review_tasks_opportunity_id", "review_tasks", ["opportunity_id"])
    op.create_index("ix_review_tasks_status", "review_tasks", ["status"])

    op.create_table(
        "user_tracked_opportunities",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("track_status", sa.String(32), nullable=False, server_default="saved"),
        sa.Column("personal_note", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "opportunity_id", name="uq_user_tracked_opp"),
        sa.CheckConstraint(
            "track_status IN ('saved', 'interested', 'applying', 'submitted', 'won', 'archived')",
            name="ck_user_tracked_status",
        ),
    )

    op.create_table(
        "saved_searches",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("filter_query", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("notify_frequency", sa.String(16), nullable=False, server_default="off"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "notify_frequency IN ('off', 'daily', 'weekly')",
            name="ck_saved_searches_notify_frequency",
        ),
    )
    op.create_index("ix_saved_searches_user_id", "saved_searches", ["user_id"])

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_type", sa.String(32), nullable=False),
        sa.Column("action", sa.String(120), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("before_state", sa.JSON(), nullable=True),
        sa.Column("after_state", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_entity_id", "audit_logs", ["entity_id"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("saved_searches")
    op.drop_table("user_tracked_opportunities")
    op.drop_table("review_tasks")
    op.drop_table("users")
    op.drop_table("dedup_clusters")
    op.drop_table("field_evidences")
    op.drop_table("opportunity_sources")
    op.drop_table("opportunity_translations")
    op.drop_table("opportunities")
    op.drop_table("raw_snapshots")
    op.drop_table("source_runs")
    op.drop_table("sources")
    op.drop_table("organizations")
    op.drop_table("categories")
