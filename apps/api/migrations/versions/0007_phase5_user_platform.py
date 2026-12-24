"""Phase 5 user platform: profiles, collections, tracker history, notifications, reminders.

Revision ID: 0007_phase5_user_platform
Revises: 0006_phase4_verification_moderation
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_phase5_user_platform"
down_revision = "0006_phase4_verification_moderation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_profiles",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("display_name", sa.String(120), nullable=True),
        sa.Column("persona", sa.String(32), nullable=True),
        sa.Column("country_code", sa.String(2), nullable=True),
        sa.Column("preferred_regions_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("education_level", sa.String(64), nullable=True),
        sa.Column("field_of_study", sa.String(120), nullable=True),
        sa.Column("skills_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("interests_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("preferred_categories_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("preferred_formats_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("experience_level", sa.String(32), nullable=True),
        sa.Column("preferred_languages_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "persona IS NULL OR persona IN ('student', 'graduate', 'researcher', 'professional', 'founder', 'developer', 'other')",
            name="ck_user_profiles_persona",
        ),
    )

    op.create_table(
        "opportunity_collections",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "name", name="uq_opportunity_collections_user_name"),
    )
    op.create_index("ix_opportunity_collections_user_id", "opportunity_collections", ["user_id"])

    op.create_table(
        "collection_items",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "collection_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("opportunity_collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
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
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "collection_id", "opportunity_id", name="uq_collection_items_collection_opp"
        ),
    )
    op.create_index("ix_collection_items_collection_id", "collection_items", ["collection_id"])
    op.create_index("ix_collection_items_user_id", "collection_items", ["user_id"])
    op.create_index("ix_collection_items_opportunity_id", "collection_items", ["opportunity_id"])

    op.add_column(
        "user_tracked_opportunities",
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "user_tracked_opportunities",
        sa.Column("personal_deadline_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "user_tracked_opportunities",
        sa.Column("application_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "user_tracked_opportunities",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.drop_constraint("ck_user_tracked_status", "user_tracked_opportunities", type_="check")
    op.create_check_constraint(
        "ck_user_tracked_status",
        "user_tracked_opportunities",
        "track_status IN ('interested', 'saved', 'preparing', 'applying', 'submitted', 'applied', 'shortlisted', 'interview', 'selected', 'won', 'rejected', 'withdrawn', 'archived')",
    )

    op.create_table(
        "application_status_history",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "tracked_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("user_tracked_opportunities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_application_status_history_tracked_id", "application_status_history", ["tracked_id"]
    )
    op.create_index(
        "ix_application_status_history_user_id", "application_status_history", ["user_id"]
    )

    op.create_table(
        "notifications",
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
            sa.ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("notification_type", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("dedup_key", sa.String(255), nullable=False),
        sa.Column(
            "delivery_status",
            sa.String(32),
            nullable=False,
            server_default="in_app_delivered",
        ),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "dedup_key", name="uq_notifications_user_dedup_key"),
        sa.CheckConstraint(
            "notification_type IN ('saved_search_match', 'deadline_upcoming', 'deadline_changed', 'postponed_or_cancelled', 'opportunity_updated', 'application_reminder', 'tracker_milestone')",
            name="ck_notifications_type",
        ),
        sa.CheckConstraint(
            "delivery_status IN ('in_app_delivered', 'pending', 'failed')",
            name="ck_notifications_delivery_status",
        ),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_opportunity_id", "notifications", ["opportunity_id"])

    op.create_table(
        "notification_preferences",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("saved_search_alerts", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("deadline_reminders", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("reminder_days_before", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "reminder_schedules",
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
            sa.ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone_hint", sa.String(64), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="scheduled"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('scheduled', 'delivered', 'cancelled')",
            name="ck_reminder_schedules_status",
        ),
    )
    op.create_index("ix_reminder_schedules_user_id", "reminder_schedules", ["user_id"])
    op.create_index(
        "ix_reminder_schedules_opportunity_id", "reminder_schedules", ["opportunity_id"]
    )


def downgrade() -> None:
    op.drop_table("reminder_schedules")
    op.drop_table("notification_preferences")
    op.drop_table("notifications")
    op.drop_table("application_status_history")

    op.drop_constraint("ck_user_tracked_status", "user_tracked_opportunities", type_="check")
    op.create_check_constraint(
        "ck_user_tracked_status",
        "user_tracked_opportunities",
        "track_status IN ('saved', 'interested', 'applying', 'submitted', 'won', 'archived')",
    )
    op.drop_column("user_tracked_opportunities", "is_active")
    op.drop_column("user_tracked_opportunities", "application_url")
    op.drop_column("user_tracked_opportunities", "personal_deadline_at")
    op.drop_column("user_tracked_opportunities", "applied_at")

    op.drop_table("collection_items")
    op.drop_table("opportunity_collections")
    op.drop_table("user_profiles")
