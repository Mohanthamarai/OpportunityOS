"""Phase 8.2.1: Partial unique index preventing concurrent duplicate active organizer submissions.

Revision ID: 0012_phase8_org_dup_unique_idx
Revises: 0011_phase7c_organizer_submissions
Create Date: 2026-12-25

DOWNGRADE WARNING:
Running ``downgrade()`` (``0012`` -> ``0011``) drops the partial unique index
``uq_org_sub_active_dup`` on ``organizer_submissions``. Existing rows are preserved.
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_phase8_org_dup_unique_idx"
down_revision = "0011_phase7c_organizer_submissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_org_sub_active_dup",
        "organizer_submissions",
        ["organizer_account_id", "canonical_url", "payload_hash"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('draft', 'submitted', 'under_review', 'converted_to_candidate')"
        ),
        sqlite_where=sa.text(
            "status IN ('draft', 'submitted', 'under_review', 'converted_to_candidate')"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_org_sub_active_dup", table_name="organizer_submissions")
