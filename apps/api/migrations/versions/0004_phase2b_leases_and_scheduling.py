"""Phase 2B DB-backed lease locking and scheduling timestamps on sources.

Revision ID: 0004_phase2b_leases_and_scheduling
Revises: 0003_phase2a_discovery_foundation
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_phase2b_leases_and_scheduling"
down_revision = "0003_phase2a_discovery_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sources", sa.Column("last_attempted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("sources", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sources", sa.Column("locked_by", sa.String(128), nullable=True))
    op.create_index(
        "ix_sources_schedulable",
        "sources",
        ["is_enabled", "circuit_state", "next_run_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_sources_schedulable", table_name="sources")
    op.drop_column("sources", "locked_by")
    op.drop_column("sources", "locked_until")
    op.drop_column("sources", "last_attempted_at")
