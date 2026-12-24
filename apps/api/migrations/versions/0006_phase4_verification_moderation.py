"""Phase 4 field-level verification, change detection, source trust, and controlled publication.

Revision ID: 0006_phase4_verification_moderation
Revises: 0005_phase3_ai_intelligence
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_phase4_verification_moderation"
down_revision = "0005_phase3_ai_intelligence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column(
            "source_authority_class",
            sa.String(32),
            nullable=False,
            server_default="unknown",
        ),
    )

    op.add_column(
        "opportunities",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "opportunities",
        sa.Column(
            "published_by_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "opportunities", sa.Column("publication_policy_version", sa.String(32), nullable=True)
    )
    op.add_column("opportunities", sa.Column("approved_version", sa.Integer(), nullable=True))
    op.add_column(
        "opportunities", sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("opportunities", sa.Column("withdrawal_reason", sa.Text(), nullable=True))

    op.drop_constraint("ck_opportunities_lifecycle_status", "opportunities", type_="check")
    op.create_check_constraint(
        "ck_opportunities_lifecycle_status",
        "opportunities",
        "lifecycle_status IN ('draft', 'upcoming', 'open', 'closing_soon', 'closed', 'completed', 'postponed', 'cancelled', 'withdrawn', 'archived', 'unknown')",
    )

    op.create_table(
        "field_verification_states",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunity_candidates.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("field_name", sa.String(120), nullable=False),
        sa.Column("proposed_value_json", sa.Text(), nullable=True),
        sa.Column("canonical_value_json", sa.Text(), nullable=True),
        sa.Column(
            "evidence_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("proposal_field_evidences.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "raw_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column(
            "reviewer_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'evidence_supported', 'verified', 'rejected', 'conflicting', 'outdated', 'not_specified')",
            name="ck_field_verification_status",
        ),
    )
    op.create_index(
        "ix_field_verification_states_opportunity_id",
        "field_verification_states",
        ["opportunity_id"],
    )
    op.create_index(
        "ix_field_verification_states_candidate_id",
        "field_verification_states",
        ["candidate_id"],
    )

    op.create_table(
        "source_change_events",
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
        sa.Column("field_name", sa.String(120), nullable=False),
        sa.Column("change_type", sa.String(64), nullable=False),
        sa.Column("previous_value_json", sa.Text(), nullable=True),
        sa.Column("new_value_json", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "old_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "new_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("raw_snapshots.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("review_status", sa.String(32), nullable=False, server_default="pending_review"),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "change_type IN ('value_changed', 'deadline_changed', 'cancellation_signal', 'postponement_signal', 'source_removed', 'link_changed')",
            name="ck_source_change_type",
        ),
        sa.CheckConstraint(
            "review_status IN ('pending_review', 'accepted', 'dismissed', 'conflict')",
            name="ck_source_change_review_status",
        ),
    )
    op.create_index(
        "ix_source_change_events_opportunity_id", "source_change_events", ["opportunity_id"]
    )

    op.create_table(
        "publication_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("policy_version", sa.String(32), nullable=False),
        sa.Column("approved_version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('publish', 'unpublish', 'withdraw')",
            name="ck_publication_decisions_action",
        ),
    )
    op.create_index(
        "ix_publication_decisions_opportunity_id", "publication_decisions", ["opportunity_id"]
    )


def downgrade() -> None:
    op.drop_table("publication_decisions")
    op.drop_table("source_change_events")
    op.drop_table("field_verification_states")

    op.drop_constraint("ck_opportunities_lifecycle_status", "opportunities", type_="check")
    op.create_check_constraint(
        "ck_opportunities_lifecycle_status",
        "opportunities",
        "lifecycle_status IN ('draft', 'upcoming', 'open', 'closing_soon', 'closed', 'archived', 'cancelled')",
    )

    op.drop_column("opportunities", "withdrawal_reason")
    op.drop_column("opportunities", "withdrawn_at")
    op.drop_column("opportunities", "approved_version")
    op.drop_column("opportunities", "publication_policy_version")
    op.drop_column("opportunities", "published_by_user_id")
    op.drop_column("opportunities", "version")
    op.drop_column("sources", "source_authority_class")
