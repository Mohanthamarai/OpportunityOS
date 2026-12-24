"""Phase 2A discovery infrastructure, taxonomy joins, staging, and versioning.

Reuses existing sources, source_runs, raw_snapshots, opportunity_sources, and
dedup_clusters tables without duplicating entities.

Revision ID: 0003_phase2a_discovery_foundation
Revises: 0002_fts_search_vector_trigger
Create Date: 2026-12-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_phase2a_discovery_foundation"
down_revision = "0002_fts_search_vector_trigger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- Extend sources ----
    op.add_column(
        "sources",
        sa.Column("connector_key", sa.String(64), nullable=False, server_default="generic"),
    )
    op.add_column(
        "sources",
        sa.Column("connector_version", sa.String(32), nullable=False, server_default="0.1.0"),
    )
    op.add_column(
        "sources",
        sa.Column("auth_method", sa.String(32), nullable=False, server_default="none"),
    )
    op.add_column("sources", sa.Column("auth_env_key", sa.String(120), nullable=True))
    op.add_column(
        "sources",
        sa.Column(
            "access_policy_approved",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "sources",
        sa.Column("coverage_scope", sa.String(64), nullable=False, server_default="global"),
    )
    op.add_column(
        "sources",
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
    )
    op.add_column(
        "sources",
        sa.Column("health_status", sa.String(32), nullable=False, server_default="unknown"),
    )
    op.add_column(
        "sources",
        sa.Column("circuit_state", sa.String(16), nullable=False, server_default="closed"),
    )
    op.add_column(
        "sources",
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("sources", sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sources", sa.Column("backoff_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sources", sa.Column("last_error_message", sa.Text(), nullable=True))
    op.add_column("sources", sa.Column("last_etag", sa.String(255), nullable=True))
    op.add_column("sources", sa.Column("last_modified_header", sa.String(255), nullable=True))
    op.add_column("sources", sa.Column("cursor_state", sa.JSON(), nullable=True))

    op.create_check_constraint(
        "ck_sources_auth_method",
        "sources",
        "auth_method IN ('none', 'api_key_header', 'api_key_query', 'bearer_env', 'oauth2_env')",
    )
    op.create_check_constraint(
        "ck_sources_health_status",
        "sources",
        "health_status IN ('unknown', 'healthy', 'degraded', 'unhealthy')",
    )
    op.create_check_constraint(
        "ck_sources_circuit_state",
        "sources",
        "circuit_state IN ('closed', 'open', 'half_open')",
    )
    op.create_check_constraint(
        "ck_sources_enabled_requires_approved_policy",
        "sources",
        "is_enabled = FALSE OR (access_policy_approved = TRUE AND permission_status IN ('official_api', 'rss_public', 'permitted'))",
    )

    # ---- Extend source_runs ----
    op.add_column("source_runs", sa.Column("connector_version", sa.String(32), nullable=True))
    op.add_column(
        "source_runs",
        sa.Column("items_unchanged", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "source_runs",
        sa.Column("items_conflicting", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "source_runs",
        sa.Column("http_requests", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("source_runs", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.add_column("source_runs", sa.Column("error_code", sa.String(64), nullable=True))
    op.add_column("source_runs", sa.Column("celery_task_id", sa.String(128), nullable=True))

    # ---- Extend raw_snapshots ----
    op.add_column(
        "raw_snapshots",
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("raw_snapshots", sa.Column("external_id", sa.String(255), nullable=True))
    op.add_column("raw_snapshots", sa.Column("connector_version", sa.String(32), nullable=True))
    op.add_column("raw_snapshots", sa.Column("parser_version", sa.String(32), nullable=True))
    op.add_column("raw_snapshots", sa.Column("response_headers_json", sa.JSON(), nullable=True))
    op.add_column("raw_snapshots", sa.Column("size_bytes", sa.Integer(), nullable=True))
    op.add_column(
        "raw_snapshots",
        sa.Column("is_compressed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.create_index("ix_raw_snapshots_source_id", "raw_snapshots", ["source_id"])
    op.create_index("ix_raw_snapshots_external_id", "raw_snapshots", ["external_id"])
    op.create_unique_constraint(
        "uq_raw_snapshot_source_url_hash",
        "raw_snapshots",
        ["source_id", "canonical_url", "content_hash"],
    )

    # ---- Extend opportunities ----
    op.add_column(
        "opportunities",
        sa.Column("reward_amount_min", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column(
        "opportunities",
        sa.Column("reward_amount_max", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column("opportunities", sa.Column("reward_interval", sa.String(32), nullable=True))
    op.add_column(
        "opportunities", sa.Column("source_external_status", sa.String(64), nullable=True)
    )

    # ---- Extend opportunity_sources ----
    op.add_column(
        "opportunity_sources",
        sa.Column("external_id", sa.String(255), nullable=True),
    )
    op.create_index("ix_opportunity_sources_external_id", "opportunity_sources", ["external_id"])
    op.create_unique_constraint(
        "uq_opp_source_external_id",
        "opportunity_sources",
        ["source_id", "external_id"],
    )

    # ---- New taxonomy tables ----
    op.create_table(
        "subcategories",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slug", sa.String(80), nullable=False, unique=True),
        sa.Column("name_en", sa.String(120), nullable=False),
        sa.Column("labels_i18n", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_subcategories_category_id", "subcategories", ["category_id"])

    op.create_table(
        "opportunity_categories",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("categories.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "subcategory_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("subcategories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.UniqueConstraint("opportunity_id", "category_id", name="uq_opp_category_pair"),
    )
    op.create_index(
        "ix_opportunity_categories_opportunity_id", "opportunity_categories", ["opportunity_id"]
    )
    op.create_index(
        "ix_opportunity_categories_category_id", "opportunity_categories", ["category_id"]
    )

    op.create_table(
        "source_categories",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("source_id", "category_id", name="uq_source_category_pair"),
    )
    op.create_index("ix_source_categories_source_id", "source_categories", ["source_id"])
    op.create_index("ix_source_categories_category_id", "source_categories", ["category_id"])

    # ---- Backfill opportunity_categories from existing opportunities.category_id ----
    op.execute(
        """
        INSERT INTO opportunity_categories (id, opportunity_id, category_id, is_primary)
        SELECT gen_random_uuid(), id, category_id, true
        FROM opportunities
        ON CONFLICT (opportunity_id, category_id) DO NOTHING;
        """
    )

    # ---- source_items ----
    op.create_table(
        "source_items",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=True),
        sa.Column("latest_content_hash", sa.String(64), nullable=True),
        sa.Column(
            "latest_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "linked_opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "external_id", name="uq_source_items_source_external_id"),
    )
    op.create_index("ix_source_items_source_id", "source_items", ["source_id"])
    op.create_index("ix_source_items_canonical_url", "source_items", ["canonical_url"])
    op.create_index(
        "ix_source_items_linked_opportunity_id", "source_items", ["linked_opportunity_id"]
    )

    # ---- opportunity_candidates ----
    op.create_table(
        "opportunity_candidates",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_item_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("source_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("original_url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("organizer_name", sa.String(255), nullable=True),
        sa.Column("official_url", sa.Text(), nullable=True),
        sa.Column("application_url", sa.Text(), nullable=True),
        sa.Column(
            "category_slugs_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")
        ),
        sa.Column("language_code", sa.String(12), nullable=False, server_default="en"),
        sa.Column("format", sa.String(32), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("region", sa.String(120), nullable=True),
        sa.Column("city", sa.String(120), nullable=True),
        sa.Column("is_global", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("original_deadline_text", sa.Text(), nullable=True),
        sa.Column("timezone_hint", sa.String(64), nullable=True),
        sa.Column("reward_amount_min", sa.Numeric(14, 2), nullable=True),
        sa.Column("reward_amount_max", sa.Numeric(14, 2), nullable=True),
        sa.Column("reward_currency", sa.String(3), nullable=True),
        sa.Column("reward_interval", sa.String(32), nullable=True),
        sa.Column("reward_summary", sa.Text(), nullable=True),
        sa.Column("fee_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("fee_currency", sa.String(3), nullable=True),
        sa.Column("eligibility_summary", sa.Text(), nullable=True),
        sa.Column("source_external_status", sa.String(64), nullable=True),
        sa.Column("connector_version", sa.String(32), nullable=True),
        sa.Column("parser_version", sa.String(32), nullable=True),
        sa.Column(
            "raw_metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_review"),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "duplicate_of_opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("is_published = FALSE", name="ck_candidates_never_published"),
        sa.CheckConstraint(
            "status IN ('pending_review', 'duplicate_suspect', 'linked_existing', 'approved', 'rejected')",
            name="ck_candidates_status",
        ),
    )
    op.create_index("ix_opportunity_candidates_source_id", "opportunity_candidates", ["source_id"])
    op.create_index(
        "ix_opportunity_candidates_source_item_id", "opportunity_candidates", ["source_item_id"]
    )
    op.create_index(
        "ix_opportunity_candidates_canonical_url", "opportunity_candidates", ["canonical_url"]
    )
    op.create_index(
        "ix_opportunity_candidates_content_hash", "opportunity_candidates", ["content_hash"]
    )
    op.create_index("ix_opportunity_candidates_status", "opportunity_candidates", ["status"])

    # ---- opportunity_versions ----
    op.create_table(
        "opportunity_versions",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "changed_fields_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'::json")
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("change_reason", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("opportunity_id", "version_number", name="uq_opp_version_number"),
    )
    op.create_index(
        "ix_opportunity_versions_opportunity_id", "opportunity_versions", ["opportunity_id"]
    )

    # ---- merge_history ----
    op.create_table(
        "merge_history",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "primary_opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "merged_opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunity_candidates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "decided_by_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decision_reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_merge_history_primary_opportunity_id", "merge_history", ["primary_opportunity_id"]
    )

    # ---- ingestion_errors ----
    op.create_table(
        "ingestion_errors",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_run_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("source_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("error_code", sa.String(64), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("target_url", sa.Text(), nullable=True),
        sa.Column("is_retryable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ingestion_errors_source_id", "ingestion_errors", ["source_id"])
    op.create_index("ix_ingestion_errors_source_run_id", "ingestion_errors", ["source_run_id"])


def downgrade() -> None:
    op.drop_table("ingestion_errors")
    op.drop_table("merge_history")
    op.drop_table("opportunity_versions")
    op.drop_table("opportunity_candidates")
    op.drop_table("source_items")
    op.drop_table("source_categories")
    op.drop_table("opportunity_categories")
    op.drop_table("subcategories")

    op.drop_constraint("uq_opp_source_external_id", "opportunity_sources", type_="unique")
    op.drop_index("ix_opportunity_sources_external_id", table_name="opportunity_sources")
    op.drop_column("opportunity_sources", "external_id")

    op.drop_column("opportunities", "source_external_status")
    op.drop_column("opportunities", "reward_interval")
    op.drop_column("opportunities", "reward_amount_max")
    op.drop_column("opportunities", "reward_amount_min")

    op.drop_constraint("uq_raw_snapshot_source_url_hash", "raw_snapshots", type_="unique")
    op.drop_index("ix_raw_snapshots_external_id", table_name="raw_snapshots")
    op.drop_index("ix_raw_snapshots_source_id", table_name="raw_snapshots")
    op.drop_column("raw_snapshots", "is_compressed")
    op.drop_column("raw_snapshots", "size_bytes")
    op.drop_column("raw_snapshots", "response_headers_json")
    op.drop_column("raw_snapshots", "parser_version")
    op.drop_column("raw_snapshots", "connector_version")
    op.drop_column("raw_snapshots", "external_id")
    op.drop_column("raw_snapshots", "source_id")

    op.drop_column("source_runs", "celery_task_id")
    op.drop_column("source_runs", "error_code")
    op.drop_column("source_runs", "duration_ms")
    op.drop_column("source_runs", "http_requests")
    op.drop_column("source_runs", "items_conflicting")
    op.drop_column("source_runs", "items_unchanged")
    op.drop_column("source_runs", "connector_version")

    op.drop_constraint("ck_sources_enabled_requires_approved_policy", "sources", type_="check")
    op.drop_constraint("ck_sources_circuit_state", "sources", type_="check")
    op.drop_constraint("ck_sources_health_status", "sources", type_="check")
    op.drop_constraint("ck_sources_auth_method", "sources", type_="check")
    op.drop_column("sources", "cursor_state")
    op.drop_column("sources", "last_modified_header")
    op.drop_column("sources", "last_etag")
    op.drop_column("sources", "last_error_message")
    op.drop_column("sources", "backoff_until")
    op.drop_column("sources", "next_run_at")
    op.drop_column("sources", "consecutive_failures")
    op.drop_column("sources", "circuit_state")
    op.drop_column("sources", "health_status")
    op.drop_column("sources", "priority")
    op.drop_column("sources", "coverage_scope")
    op.drop_column("sources", "access_policy_approved")
    op.drop_column("sources", "auth_env_key")
    op.drop_column("sources", "auth_method")
    op.drop_column("sources", "connector_version")
    op.drop_column("sources", "connector_key")
