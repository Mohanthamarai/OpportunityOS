"""Phase 8.2.1 unit tests: fail-closed rate limiter config, trusted proxy IP, Redis failure 503."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from opportunityos.core.config import Settings
from opportunityos.modules.organizers import router as org_router


def test_settings_forbid_in_memory_rate_limiter_in_prod_and_staging():
    for env in ("production", "staging"):
        with pytest.raises(ValidationError):
            Settings(app_env=env, allow_in_memory_rate_limiter=True)
        # False is allowed
        s = Settings(app_env=env, allow_in_memory_rate_limiter=False)
        assert s.allow_in_memory_rate_limiter is False

    for env in ("development", "test"):
        s = Settings(app_env=env, allow_in_memory_rate_limiter=True)
        assert s.allow_in_memory_rate_limiter is True


def test_resolve_client_ip_ignores_spoofed_xff_from_untrusted_peer():
    settings_no_proxy = Settings(trusted_proxy_ips=[])
    req = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.10"),
        headers={"x-forwarded-for": "198.51.100.99"},
    )
    assert org_router._resolve_client_ip(req, settings_no_proxy) == "203.0.113.10"

    settings_trusted = Settings(trusted_proxy_ips=["10.0.0.1", "10.0.0.2"])
    req_proxied = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.1"),
        headers={"x-forwarded-for": "198.51.100.5, 203.0.113.7, 10.0.0.2"},
    )
    # Rightmost untrusted hop is 203.0.113.7 (ignores spoofed leftmost 198.51.100.5)
    assert org_router._resolve_client_ip(req_proxied, settings_trusted) == "203.0.113.7"


async def test_production_redis_failure_fails_closed_with_503(monkeypatch):
    prod_settings = Settings(app_env="production", allow_in_memory_rate_limiter=False)
    monkeypatch.setattr(org_router, "get_settings", lambda: prod_settings)

    class BrokenRedis:
        async def eval(self, *_args, **_kwargs):
            raise ConnectionError("Redis unavailable")

    monkeypatch.setattr(org_router, "_get_shared_redis_client", lambda _s: BrokenRedis())
    with pytest.raises(HTTPException) as exc:
        await org_router._enforce_submission_rate_limit(
            user_id="user-1",
            client_ip="203.0.113.10",
        )
    assert exc.value.status_code == 503
