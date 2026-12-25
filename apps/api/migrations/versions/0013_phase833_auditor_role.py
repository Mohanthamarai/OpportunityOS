"""Phase 8.3.3.4: Expand users.role CHECK constraint to include 'auditor'.

Revision ID: 0013_phase833_auditor_role
Revises: 0012_phase8_org_dup_unique_idx
Create Date: 2026-12-25

DOWNGRADE CONSEQUENCE:
Running ``downgrade()`` (``0013`` -> ``0012``) narrows ``ck_users_role`` back to
``('user', 'reviewer', 'admin')``. If any user rows currently have
``role = 'auditor'``, downgrade aborts explicitly with a RuntimeError rather than
silently mutating or failing ambiguously — operators must reassign those rows
before downgrading. Existing user/reviewer/admin rows are preserved untouched.
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_phase833_auditor_role"
down_revision = "0012_phase8_org_dup_unique_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("ck_users_role", type_="check")
        batch_op.create_check_constraint(
            "ck_users_role",
            "role IN ('user', 'auditor', 'reviewer', 'admin')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    auditor_count = bind.execute(
        sa.text("SELECT count(*) FROM users WHERE role = 'auditor'")
    ).scalar()
    if auditor_count and int(auditor_count) > 0:
        raise RuntimeError(
            f"Cannot downgrade 0013 -> 0012 while {auditor_count} user row(s) have "
            "role='auditor'. Reassign them to 'user', 'reviewer', or 'admin' first."
        )
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("ck_users_role", type_="check")
        batch_op.create_check_constraint(
            "ck_users_role",
            "role IN ('user', 'reviewer', 'admin')",
        )
