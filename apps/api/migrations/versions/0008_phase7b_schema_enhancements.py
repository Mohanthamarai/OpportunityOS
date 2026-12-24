"""Phase 7B Work Package E: structured fees, original deadline text, applicant eligibility countries.

Revision ID: 0008_phase7b_schema_enhancements
Revises: 0007_phase5_user_platform
Create Date: 2026-12-25

DOWNGRADE WARNING:
Running ``downgrade()`` (``0008`` -> ``0007``) permanently drops the
``opportunity_eligibility_countries`` table and the ``fee_amount``,
``fee_currency``, and ``original_deadline_text`` columns on ``opportunities``,
removing any data stored in those newly introduced columns and table.
Pre-existing columns and records are preserved.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_phase7b_schema_enhancements"
down_revision = "0007_phase5_user_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "opportunities",
        sa.Column("original_deadline_text", sa.Text(), nullable=True),
    )
    op.add_column(
        "opportunities",
        sa.Column("fee_amount", sa.Numeric(14, 2), nullable=True),
    )
    op.add_column(
        "opportunities",
        sa.Column("fee_currency", sa.String(3), nullable=True),
    )

    op.create_check_constraint(
        "ck_opportunities_fee_amount_non_negative",
        "opportunities",
        "fee_amount IS NULL OR fee_amount >= 0",
    )
    op.create_check_constraint(
        "ck_opportunities_fee_currency_format",
        "opportunities",
        "fee_currency IS NULL OR (length(fee_currency) = 3 AND fee_currency = upper(fee_currency))",
    )
    op.create_check_constraint(
        "ck_opportunities_positive_fee_requires_currency",
        "opportunities",
        "fee_amount IS NULL OR fee_amount = 0 OR fee_currency IS NOT NULL",
    )

    op.create_table(
        "opportunity_eligibility_countries",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "opportunity_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("country_code", sa.String(2), nullable=False),
        sa.Column("rule_type", sa.String(16), nullable=False),
        sa.UniqueConstraint("opportunity_id", "country_code", name="uq_opp_eligibility_country"),
        sa.CheckConstraint(
            "rule_type IN ('included', 'excluded')",
            name="ck_opp_eligibility_rule_type",
        ),
        sa.CheckConstraint(
            "length(country_code) = 2 AND country_code = upper(country_code)",
            name="ck_opp_eligibility_country_code_format",
        ),
    )
    op.create_index(
        "ix_opportunity_eligibility_countries_opportunity_id",
        "opportunity_eligibility_countries",
        ["opportunity_id"],
    )
    op.create_index(
        "ix_opp_eligibility_country_rule_opp",
        "opportunity_eligibility_countries",
        ["country_code", "rule_type", "opportunity_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_opp_eligibility_country_rule_opp",
        table_name="opportunity_eligibility_countries",
    )
    op.drop_index(
        "ix_opportunity_eligibility_countries_opportunity_id",
        table_name="opportunity_eligibility_countries",
    )
    op.drop_table("opportunity_eligibility_countries")

    op.drop_constraint(
        "ck_opportunities_positive_fee_requires_currency",
        "opportunities",
        type_="check",
    )
    op.drop_constraint(
        "ck_opportunities_fee_currency_format",
        "opportunities",
        type_="check",
    )
    op.drop_constraint(
        "ck_opportunities_fee_amount_non_negative",
        "opportunities",
        type_="check",
    )

    op.drop_column("opportunities", "fee_currency")
    op.drop_column("opportunities", "fee_amount")
    op.drop_column("opportunities", "original_deadline_text")
