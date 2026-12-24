import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings, get_settings
from opportunityos.core.security import AuthenticatedPrincipal, get_current_user
from opportunityos.db.base import Base
from opportunityos.db.models import (
    AuditLog,
    Category,
    Opportunity,
    OpportunityCandidate,
    Source,
    User,
)
from opportunityos.db.seed_categories import seed_categories
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app
from opportunityos.modules.sources.service import register_source

ADMIN_ID = "11111111-1111-4111-8111-1111111111aa"
TARGET_ID = "22222222-2222-4222-8222-2222222222bb"


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await seed_categories(session)
        yield session
    await engine.dispose()


async def test_admin_ops_rbac_metrics_secrets_and_role_management(db_session: AsyncSession):
    cat = await db_session.scalar(select(Category).where(Category.slug == "grant"))
    assert cat is not None

    src = await register_source(
        db_session,
        Source(
            name="Ops Source",
            connector_type="api",
            connector_key="grants_gov_api",
            base_url="https://api.grants.gov/v1/api/search2",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=True,
            health_status="healthy",
        ),
    )
    db_session.add_all(
        [
            Opportunity(
                category_id=cat.id,
                canonical_slug="pub-grant",
                title="Published Grant",
                verification_status="verified",
                lifecycle_status="open",
                is_published=True,
                country_code="US",
            ),
            OpportunityCandidate(
                source_id=src.id,
                original_url="https://example.org/c1",
                canonical_url="https://example.org/c1",
                content_hash="c" * 64,
                title="Unpublished Candidate",
                status="pending_review",
                is_published=False,
            ),
            User(id=ADMIN_ID, email="admin@example.org", role="admin"),
            User(id=TARGET_ID, email="alice@example.org", role="user"),
        ]
    )
    await db_session.commit()

    app = create_app()
    current_role = {"role": "user", "id": TARGET_ID}
    secret_key = "sk-super-secret-never-leak"

    async def override_db():
        yield db_session

    async def override_user():
        return AuthenticatedPrincipal(
            user_id=current_role["id"],
            email="u@example.org",
            role=current_role["role"],  # type: ignore[arg-type]
            raw_claims={},
        )

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_settings] = lambda: Settings(
        ai_provider="openai_compatible",
        ai_model="gpt-test",
        ai_api_key=secret_key,
        redis_url="redis://127.0.0.1:1/0",
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Ordinary user denied ALL admin control center endpoints
        assert (await client.get("/api/v1/admin/overview")).status_code == 403
        assert (await client.get("/api/v1/admin/ai/overview")).status_code == 403
        assert (await client.get("/api/v1/admin/analytics")).status_code == 403
        assert (await client.get("/api/v1/admin/users")).status_code == 403
        assert (await client.get("/api/v1/admin/system-health")).status_code == 403

        # Auditor read-only on ops endpoints; denied user management
        current_role["role"] = "auditor"
        ov = await client.get("/api/v1/admin/overview")
        assert ov.status_code == 200
        # Candidates strictly separated from published opportunities!
        assert ov.json()["published_opportunities"] == 1
        assert ov.json()["candidates_pending_review"] == 1
        assert (await client.get("/api/v1/admin/runs")).status_code == 200
        assert (await client.get("/api/v1/admin/analytics")).status_code == 200
        assert (await client.get("/api/v1/admin/opportunities")).status_code == 200
        assert (await client.get("/api/v1/admin/users")).status_code == 403

        # AI overview never leaks API key value
        ai_ov = await client.get("/api/v1/admin/ai/overview")
        assert ai_ov.status_code == 200
        assert ai_ov.json()["api_key_configured"] is True
        assert secret_key not in ai_ov.text
        assert ai_ov.json()["estimated_cost_usd"] is None

        # System health never leaks connection URLs & reports unreachable Redis honestly
        health = await client.get("/api/v1/admin/system-health")
        assert health.status_code == 200
        assert "127.0.0.1:1" not in health.text
        comps = {c["component"]: c["status"] for c in health.json()["components"]}
        assert comps["api"] == "healthy"
        assert comps["database"] == "healthy"
        assert comps["redis"] == "unavailable"

        # Reviewer denied admin-only user management
        current_role["role"] = "reviewer"
        assert (await client.get("/api/v1/admin/users")).status_code == 403

        # Admin can list users & update role with audit log, but cannot self-demote
        current_role["role"] = "admin"
        current_role["id"] = ADMIN_ID
        assert (await client.get("/api/v1/admin/users")).status_code == 200
        assert (
            await client.patch(
                f"/api/v1/admin/users/{ADMIN_ID}/role",
                json={"role": "user", "reason": "self demote attempt"},
            )
        ).status_code == 400

        upd = await client.patch(
            f"/api/v1/admin/users/{TARGET_ID}/role",
            json={"role": "reviewer", "reason": "Promoted to moderation team"},
        )
        assert upd.status_code == 200
        assert upd.json()["role"] == "reviewer"

    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == TARGET_ID, AuditLog.action == "user.role_updated"
        )
    )
    assert audit is not None
    assert audit.before_state == {"role": "user"}
    assert audit.after_state == {"role": "reviewer", "reason": "Promoted to moderation team"}
