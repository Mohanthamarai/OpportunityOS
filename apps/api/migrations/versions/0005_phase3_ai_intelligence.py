"""Phase 3 AI extraction runs, proposals, field-level evidence, and classification proposals.

Enforces hard DB CHECK constraints ensuring AI proposals are NEVER automatically
marked verified or published.

Revision ID: 0005_phase3_ai_intelligence
Revises: 0004_phase2b_leases_and_scheduling
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_phase3_ai_intelligence"
down_revision = "0004_phase2b_leases_and_scheduling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_extraction_runs",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunity_candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="running"),
        sa.Column("detected_language", sa.String(16), nullable=True),
        sa.Column("extraction_language", sa.String(16), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "candidate_id",
            "raw_snapshot_id",
            "schema_version",
            "prompt_version",
            name="uq_ai_run_idempotent",
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ck_ai_extraction_runs_status",
        ),
    )
    op.create_index("ix_ai_extraction_runs_candidate_id", "ai_extraction_runs", ["candidate_id"])
    op.create_index(
        "ix_ai_extraction_runs_raw_snapshot_id", "ai_extraction_runs", ["raw_snapshot_id"]
    )
    op.create_index("ix_ai_extraction_runs_request_id", "ai_extraction_runs", ["request_id"])

    op.create_table(
        "extraction_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "run_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("ai_extraction_runs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunity_candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column(
            "extracted_fields_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
        sa.Column("original_language", sa.String(16), nullable=True),
        sa.Column(
            "language_uncertain", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("translated_summary_en", sa.Text(), nullable=True),
        sa.Column(
            "validation_warnings_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        sa.Column(
            "validation_status", sa.String(32), nullable=False, server_default="pending_review"
        ),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("is_verified = FALSE", name="ck_extraction_proposals_never_verified"),
        sa.CheckConstraint("is_published = FALSE", name="ck_extraction_proposals_never_published"),
        sa.CheckConstraint(
            "validation_status IN ('pending_review', 'valid_with_warnings', 'rejected')",
            name="ck_extraction_proposals_validation_status",
        ),
    )
    op.create_index(
        "ix_extraction_proposals_candidate_id", "extraction_proposals", ["candidate_id"]
    )

    op.create_table(
        "proposal_field_evidences",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "proposal_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("extraction_proposals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("field_name", sa.String(120), nullable=False),
        sa.Column("extracted_value_json", sa.Text(), nullable=False),
        sa.Column("evidence_excerpt", sa.Text(), nullable=True),
        sa.Column("match_start_offset", sa.Integer(), nullable=True),
        sa.Column("match_end_offset", sa.Integer(), nullable=True),
        sa.Column("extraction_model", sa.String(120), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("evidence_validation_status", sa.String(32), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("is_verified = FALSE", name="ck_proposal_evidences_never_verified"),
        sa.CheckConstraint(
            "evidence_validation_status IN ('matched', 'fabricated_rejected', 'missing_evidence', 'invalid_value')",
            name="ck_proposal_evidences_status",
        ),
    )
    op.create_index(
        "ix_proposal_field_evidences_proposal_id", "proposal_field_evidences", ["proposal_id"]
    )

    op.create_table(
        "classification_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "proposal_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("extraction_proposals.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "primary_category_slug",
            sa.String(64),
            sa.ForeignKey("categories.slug", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "suggested_category_slugs_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        sa.Column(
            "rejected_invalid_slugs_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        sa.Column(
            "subcategory_suggestions_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
        sa.Column("original_source_classification", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_review"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending_review', 'uncertain', 'rejected')",
            name="ck_classification_proposals_status",
        ),
    )


def downgrade() -> None:
    op.drop_table("classification_proposals")
    op.drop_table("proposal_field_evidences")
    op.drop_table("extraction_proposals")
    op.drop_table("ai_extraction_runs")
