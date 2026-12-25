"""Add language-neutral PostgreSQL FTS trigger for opportunities.search_vector.

Uses PostgreSQL 'simple' configuration so tokenization works uniformly across
languages without English-only stemming distortion. Future multilingual phases
can add per-language tsvector configs on opportunity_translations or an external
search engine.

Revision ID: 0002_fts_search_vector_trigger
Revises: 0001_initial_schema
Create Date: 2026-12-24
"""

from alembic import op

revision = "0002_fts_search_vector_trigger"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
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

    # Backfill existing rows
    op.execute(
        """
        UPDATE opportunities
        SET search_vector =
            setweight(to_tsvector('simple', coalesce(title, '')), 'A') ||
            setweight(to_tsvector('simple', coalesce(summary, '')), 'B') ||
            setweight(to_tsvector('simple', coalesce(description, '')), 'C')
        WHERE search_vector IS NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_opportunities_search_vector ON opportunities;")
    op.execute("DROP FUNCTION IF EXISTS opportunities_search_vector_update();")
