"""Phase 7C.3.2: Multilingual PostgreSQL search (unaccent + expanded FTS + translation search_vector).

Revision ID: 0010_phase7c_multilingual_search
Revises: 0009_phase7c_language_and_translations
Create Date: 2026-12-25

DOWNGRADE WARNING:
Running ``downgrade()`` (``0010`` -> ``0009``) drops
``opportunity_translations.search_vector``, its trigger/function/GIN index, and
``ix_opportunities_summary_trgm``, and restores the ``0002`` trigger definition
on ``opportunities``. Pre-existing opportunity and translation rows are preserved.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_phase7c_multilingual_search"
down_revision = "0009_phase7c_language_and_translations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Update opportunities FTS trigger to use unaccent + simple and index
    #    title (A), summary (B), description (C), eligibility_summary (D), reward_summary (D).
    op.execute(
        """
        CREATE OR REPLACE FUNCTION opportunities_search_vector_update()
        RETURNS trigger AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.title, ''))), 'A') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.summary, ''))), 'B') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.description, ''))), 'C') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.eligibility_summary, ''))), 'D') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.reward_summary, ''))), 'D');
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_opportunities_search_vector ON opportunities;")
    op.execute(
        """
        CREATE TRIGGER trg_opportunities_search_vector
        BEFORE INSERT OR UPDATE OF title, summary, description, eligibility_summary, reward_summary
        ON opportunities
        FOR EACH ROW
        EXECUTE FUNCTION opportunities_search_vector_update();
        """
    )
    op.execute(
        """
        UPDATE opportunities
        SET search_vector =
            setweight(to_tsvector('simple', unaccent(coalesce(title, ''))), 'A') ||
            setweight(to_tsvector('simple', unaccent(coalesce(summary, ''))), 'B') ||
            setweight(to_tsvector('simple', unaccent(coalesce(description, ''))), 'C') ||
            setweight(to_tsvector('simple', unaccent(coalesce(eligibility_summary, ''))), 'D') ||
            setweight(to_tsvector('simple', unaccent(coalesce(reward_summary, ''))), 'D');
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_opportunities_summary_trgm "
        "ON opportunities USING GIN (summary gin_trgm_ops)"
    )

    # 2. Add search_vector + trigger + GIN index on opportunity_translations.
    op.add_column(
        "opportunity_translations",
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True),
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION opp_translations_search_vector_update()
        RETURNS trigger AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.title, ''))), 'A') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.summary, ''))), 'B') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.description, ''))), 'C') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.eligibility_summary, ''))), 'D') ||
                setweight(to_tsvector('simple', unaccent(coalesce(NEW.reward_summary, ''))), 'D');
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_opp_translations_search_vector ON opportunity_translations;"
    )
    op.execute(
        """
        CREATE TRIGGER trg_opp_translations_search_vector
        BEFORE INSERT OR UPDATE OF title, summary, description, eligibility_summary, reward_summary
        ON opportunity_translations
        FOR EACH ROW
        EXECUTE FUNCTION opp_translations_search_vector_update();
        """
    )
    op.execute(
        """
        UPDATE opportunity_translations
        SET search_vector =
            setweight(to_tsvector('simple', unaccent(coalesce(title, ''))), 'A') ||
            setweight(to_tsvector('simple', unaccent(coalesce(summary, ''))), 'B') ||
            setweight(to_tsvector('simple', unaccent(coalesce(description, ''))), 'C') ||
            setweight(to_tsvector('simple', unaccent(coalesce(eligibility_summary, ''))), 'D') ||
            setweight(to_tsvector('simple', unaccent(coalesce(reward_summary, ''))), 'D');
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_opp_translations_search_vector "
        "ON opportunity_translations USING GIN (search_vector)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_opp_translations_search_vector")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_opp_translations_search_vector ON opportunity_translations;"
    )
    op.execute("DROP FUNCTION IF EXISTS opp_translations_search_vector_update();")
    op.drop_column("opportunity_translations", "search_vector")

    op.execute("DROP INDEX IF EXISTS ix_opportunities_summary_trgm")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION opportunities_search_vector_update()
        RETURNS trigger AS $$
        BEGIN
            NEW.search_vector :=
                setweight(to_tsvector('simple', coalesce(NEW.title, '')), 'A') ||
                setweight(to_tsvector('simple', coalesce(NEW.summary, '')), 'B') ||
                setweight(to_tsvector('simple', coalesce(NEW.description, '')), 'C');
            RETURN NEW;
        END
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_opportunities_search_vector ON opportunities;")
    op.execute(
        """
        CREATE TRIGGER trg_opportunities_search_vector
        BEFORE INSERT OR UPDATE OF title, summary, description
        ON opportunities
        FOR EACH ROW
        EXECUTE FUNCTION opportunities_search_vector_update();
        """
    )
    op.execute(
        """
        UPDATE opportunities
        SET search_vector =
            setweight(to_tsvector('simple', coalesce(title, '')), 'A') ||
            setweight(to_tsvector('simple', coalesce(summary, '')), 'B') ||
            setweight(to_tsvector('simple', coalesce(description, '')), 'C');
        """
    )
