"""Phase 7C.2: BCP 47 language columns, translation provenance/staleness, and multilingual search indexes.

Revision ID: 0009_phase7c_language_and_translations
Revises: 0008_phase7b_schema_enhancements
Create Date: 2026-12-25

DOWNGRADE WARNING:
Running ``downgrade()`` (``0009`` -> ``0008``) permanently drops the added
translation provenance/staleness columns (``source_language_tag``,
``source_content_hash``, ``eligibility_summary``, ``reward_summary``,
``is_stale``, ``provider``, ``model``, ``prompt_version``,
``reviewed_by_user_id``, ``reviewed_at``, ``created_at``) and
``raw_snapshots.source_language_tag``, as well as the translation GIN indexes.
Pre-existing columns and records are preserved.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009_phase7c_language_and_translations"
down_revision = "0008_phase7b_schema_enhancements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")

    # Widen language_code columns to support full BCP 47 tags (up to 35 chars).
    op.alter_column(
        "opportunities",
        "language_code",
        existing_type=sa.String(12),
        type_=sa.String(35),
        existing_nullable=False,
    )
    op.alter_column(
        "opportunity_candidates",
        "language_code",
        existing_type=sa.String(12),
        type_=sa.String(35),
        existing_nullable=False,
    )
    op.alter_column(
        "opportunity_translations",
        "language_code",
        existing_type=sa.String(12),
        type_=sa.String(35),
        existing_nullable=False,
    )
    op.alter_column(
        "users",
        "preferred_language",
        existing_type=sa.String(12),
        type_=sa.String(35),
        existing_nullable=False,
    )

    op.add_column(
        "raw_snapshots",
        sa.Column("source_language_tag", sa.String(35), nullable=True),
    )

    # Additive provenance, content-hash, and staleness columns on opportunity_translations.
    op.add_column(
        "opportunity_translations",
        sa.Column("source_language_tag", sa.String(35), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("source_content_hash", sa.String(64), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("eligibility_summary", sa.Text(), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("reward_summary", sa.Text(), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("is_stale", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("provider", sa.String(64), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("model", sa.String(120), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("prompt_version", sa.String(32), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column(
            "reviewed_by_user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "opportunity_translations",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.execute(
        "CREATE INDEX ix_opp_translations_title_trgm "
        "ON opportunity_translations USING GIN (title gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_opp_translations_summary_trgm "
        "ON opportunity_translations USING GIN (summary gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_opp_translations_summary_trgm")
    op.execute("DROP INDEX IF EXISTS ix_opp_translations_title_trgm")

    op.drop_column("opportunity_translations", "created_at")
    op.drop_column("opportunity_translations", "reviewed_at")
    op.drop_column("opportunity_translations", "reviewed_by_user_id")
    op.drop_column("opportunity_translations", "prompt_version")
    op.drop_column("opportunity_translations", "model")
    op.drop_column("opportunity_translations", "provider")
    op.drop_column("opportunity_translations", "is_stale")
    op.drop_column("opportunity_translations", "reward_summary")
    op.drop_column("opportunity_translations", "eligibility_summary")
    op.drop_column("opportunity_translations", "source_content_hash")
    op.drop_column("opportunity_translations", "source_language_tag")

    op.drop_column("raw_snapshots", "source_language_tag")

    op.alter_column(
        "users",
        "preferred_language",
        existing_type=sa.String(35),
        type_=sa.String(12),
        existing_nullable=False,
    )
    op.alter_column(
        "opportunity_translations",
        "language_code",
        existing_type=sa.String(35),
        type_=sa.String(12),
        existing_nullable=False,
    )
    op.alter_column(
        "opportunity_candidates",
        "language_code",
        existing_type=sa.String(35),
        type_=sa.String(12),
        existing_nullable=False,
    )
    op.alter_column(
        "opportunities",
        "language_code",
        existing_type=sa.String(35),
        type_=sa.String(12),
        existing_nullable=False,
    )
