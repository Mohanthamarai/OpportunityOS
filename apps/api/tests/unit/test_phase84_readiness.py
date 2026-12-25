"""Phase 8.4 tests: fail-closed /ready database & Redis checks."""

from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from opportunityos.core.config import Settings
from opportunityos.main import create_app


def _mock_db_ok():
    session = AsyncMock()
    session.execute = AsyncMock(return_value=1)
    cm = AsyncMock()
    cm.__aenter__.return_value = session
    cm.__aexit__.return_value = False
    return MagicMock(return_value=cm)


def _mock_db_fail():
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=RuntimeError("db down"))
    cm = AsyncMock()
    cm.__aenter__.return_value = session
    cm.__aexit__.return_value = False
    return MagicMock(return_value=cm)


def test_ready_dev_skips_redis_and_returns_ok():
    settings = Settings(app_env="development")
    with (
        patch("opportunityos.main.get_settings", return_value=settings),
        patch("opportunityos.main.get_session_factory", return_value=_mock_db_ok()),
    ):
        client = TestClient(create_app())
        resp = client.get("/ready")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ready", "database": "ok", "redis": "skipped"}


def test_ready_db_failure_returns_503_without_leaking_details():
    settings = Settings(app_env="development")
    with (
        patch("opportunityos.main.get_settings", return_value=settings),
        patch("opportunityos.main.get_session_factory", return_value=_mock_db_fail()),
    ):
        client = TestClient(create_app())
        resp = client.get("/ready")
        assert resp.status_code == 503
        assert resp.json()["detail"] == "Database readiness check failed."
        assert "db down" not in resp.text


def test_ready_production_checks_redis_and_fails_closed():
    settings = Settings(
        app_env="production",
        cors_origins=["https://opportunityos.example"],
        allow_in_memory_rate_limiter=False,
        snapshot_storage_backend="local",
    )
    ok_redis = AsyncMock()
    ok_redis.ping = AsyncMock(return_value=True)
    with (
        patch("opportunityos.main.get_settings", return_value=settings),
        patch("opportunityos.main.get_session_factory", return_value=_mock_db_ok()),
        patch(
            "opportunityos.modules.organizers.router._get_shared_redis_client",
            return_value=ok_redis,
        ),
    ):
        client = TestClient(create_app())
        resp = client.get("/ready")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ready", "database": "ok", "redis": "ok"}

    bad_redis = AsyncMock()
    bad_redis.ping = AsyncMock(side_effect=ConnectionError("redis offline"))
    with (
        patch("opportunityos.main.get_settings", return_value=settings),
        patch("opportunityos.main.get_session_factory", return_value=_mock_db_ok()),
        patch(
            "opportunityos.modules.organizers.router._get_shared_redis_client",
            return_value=bad_redis,
        ),
    ):
        client = TestClient(create_app())
        resp = client.get("/ready")
        assert resp.status_code == 503
        assert resp.json()["detail"] == "Redis readiness check failed."
        assert "redis offline" not in resp.text
