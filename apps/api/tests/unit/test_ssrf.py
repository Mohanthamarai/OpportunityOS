import socket

import httpx
import pytest

from opportunityos.core.ssrf import (
    DisallowedContentTypeError,
    ResponseLimitError,
    SSRFError,
    is_blocked_ip,
    redact_headers,
    resolve_and_validate_host,
    safe_http_fetch,
)


def _public_resolver(_host: str, _port: int):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def _private_resolver(_host: str, _port: int):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 80))]


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "0.0.0.0",
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:127.0.0.1",
    ],
)
def test_blocks_private_and_special_ips(ip: str):
    assert is_blocked_ip(ip) is True


def test_allows_public_ip():
    assert is_blocked_ip("93.184.216.34") is False
    assert is_blocked_ip("2606:2800:220:1:248:1893:25c8:1946") is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/feed.xml",
        "http://user:pass@example.com/api",
        "http://localhost/admin",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://127.0.0.1:8000/health",
        "http://169.254.169.254/latest/meta-data/",
        "https://example.com/\r\nInjected: yes",
    ],
)
def test_rejects_unsafe_urls(bad_url: str):
    with pytest.raises(SSRFError):
        resolve_and_validate_host(bad_url, resolver=_public_resolver)


def test_rejects_dns_resolving_to_private_ip():
    with pytest.raises(SSRFError):
        resolve_and_validate_host("https://evil.example.com/", resolver=_private_resolver)


def test_redact_headers_strips_secrets():
    out = redact_headers(
        {
            "Authorization": "Bearer secret",
            "Authorization-Key": "usajobs-key",
            "X-API-Key": "xyz",
            "Cookie": "sid=123",
            "Content-Type": "application/json",
        }
    )
    assert out["authorization"] == "[REDACTED]"
    assert out["authorization-key"] == "[REDACTED]"
    assert out["x-api-key"] == "[REDACTED]"
    assert out["cookie"] == "[REDACTED]"
    assert out["content-type"] == "application/json"


async def test_safe_fetch_blocks_redirect_to_internal_host():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:8000/secret"})

    transport = httpx.MockTransport(handler)
    with pytest.raises(SSRFError):
        await safe_http_fetch(
            "https://public.example.org/start",
            resolver=_public_resolver,
            transport=transport,
        )


async def test_safe_fetch_enforces_redirect_limit_size_and_content_type():
    def loop_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://public.example.org/next"})

    with pytest.raises(SSRFError):
        await safe_http_fetch(
            "https://public.example.org/start",
            max_redirects=2,
            resolver=_public_resolver,
            transport=httpx.MockTransport(loop_handler),
        )

    def big_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=b"a" * 2048,
        )

    with pytest.raises(ResponseLimitError):
        await safe_http_fetch(
            "https://public.example.org/big",
            max_bytes=512,
            resolver=_public_resolver,
            transport=httpx.MockTransport(big_handler),
        )

    def bin_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/octet-stream"},
            content=b"binary",
        )

    with pytest.raises(DisallowedContentTypeError):
        await safe_http_fetch(
            "https://public.example.org/bin",
            resolver=_public_resolver,
            transport=httpx.MockTransport(bin_handler),
        )


async def test_safe_fetch_success_redacts_headers():
    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-type": "application/json; charset=utf-8",
                "set-cookie": "session=secret",
            },
            content=b'{"ok": true}',
        )

    res = await safe_http_fetch(
        "https://public.example.org/data",
        headers={"Authorization": "Bearer live-secret"},
        resolver=_public_resolver,
        transport=httpx.MockTransport(ok_handler),
    )
    assert res.status_code == 200
    assert res.content_type == "application/json"
    assert res.body == b'{"ok": true}'
    assert res.headers["set-cookie"] == "[REDACTED]"
    assert res.resolved_ip == "93.184.216.34"
