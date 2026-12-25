"""Phase 7C.5: Organizer accounts and untrusted submission intake tables.

Revision ID: 0011_phase7c_organizer_submissions
Revises: 0010_phase7c_multilingual_search
Create Date: 2026-12-25

DOWNGRADE WARNING:
Running ``downgrade()`` (``0011`` -> ``0010``) permanently drops the
``organizer_submissions`` and ``organizer_accounts`` tables and any data
stored in them. Pre-existing opportunities, candidates, users, and
provenance tables are preserved.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011_phase7c_organizer_submissions"
down_revision = "0010_phase7c_multilingual_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organizer_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("organizations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("organization_name", sa.String(255), nullable=False),
        sa.Column("official_domain", sa.String(255), nullable=True),
        sa.Column(
            "identity_status",
            sa.String(32),
            nullable=False,
            server_default="unverified",
        ),
        sa.Column(
            "verified_by_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "identity_status IN ('unverified', 'domain_verified', 'manually_verified', 'suspended')",
            name="ck_organizer_accounts_identity_status",
        ),
    )
    op.create_index("ix_organizer_accounts_user_id", "organizer_accounts", ["user_id"])
    op.create_index(
        "ix_organizer_accounts_identity_status", "organizer_accounts", ["identity_status"]
    )

    op.create_table(
        "organizer_submissions",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "organizer_account_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("organizer_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "submitted_by_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("official_url", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("application_url", sa.Text(), nullable=True),
        sa.Column("category_slugs_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("source_language_tag", sa.String(35), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("original_deadline_text", sa.Text(), nullable=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="submitted"),
        sa.Column(
            "converted_candidate_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunity_candidates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewer_note", sa.Text(), nullable=True),
        sa.Column(
            "reviewed_by_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'submitted', 'under_review', 'converted_to_candidate', 'rejected', 'spam')",
            name="ck_organizer_submissions_status",
        ),
    )
    op.create_index(
        "ix_organizer_submissions_account_id",
        "organizer_submissions",
        ["organizer_account_id"],
    )
    op.create_index(
        "ix_organizer_submissions_submitted_by",
        "organizer_submissions",
        ["submitted_by_user_id"],
    )
    op.create_index(
        "ix_organizer_submissions_status",
        "organizer_submissions",
        ["status"],
    )
    op.create_index(
        "ix_organizer_submissions_canonical_url",
        "organizer_submissions",
        ["canonical_url"],
    )


def downgrade() -> None:
    op.drop_index("ix_organizer_submissions_canonical_url", table_name="organizer_submissions")
    op.drop_index("ix_organizer_submissions_status", table_name="organizer_submissions")
    op.drop_index("ix_organizer_submissions_submitted_by", table_name="organizer_submissions")
    op.drop_index("ix_organizer_submissions_account_id", table_name="organizer_submissions")
    op.drop_table("organizer_submissions")

    op.drop_index("ix_organizer_accounts_identity_status", table_name="organizer_accounts")
    op.drop_index("ix_organizer_accounts_user_id", table_name="organizer_accounts")
    op.drop_table("organizer_accounts")
