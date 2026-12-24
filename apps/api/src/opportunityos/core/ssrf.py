import ipaddress
import socket
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

ALLOWED_SCHEMES = frozenset({"http", "https"})
DEFAULT_ALLOWED_CONTENT_TYPES = frozenset(
    {
        "application/json",
        "application/ld+json",
        "application/rss+xml",
        "application/atom+xml",
        "application/xml",
        "text/xml",
        "text/html",
        "text/plain",
        "application/feed+json",
    }
)
REDACTED_HEADER_NAMES = frozenset(
    {
        "authorization",
        "authorization-key",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api-key",
        "proxy-authorization",
    }
)
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.internal",
    }
)


class SSRFError(ValueError):
    """Raised when an outbound URL violates SSRF or fetch safety policy."""


class ResponseLimitError(ValueError):
    """Raised when an HTTP response exceeds the configured byte cap."""


class DisallowedContentTypeError(ValueError):
    """Raised when an HTTP response returns an unexpected content type."""


@dataclass(frozen=True)
class SafeFetchResult:
    final_url: str
    status_code: int
    content_type: str
    body: bytes
    headers: dict[str, str]  # Sensitive headers redacted
    redirect_chain: tuple[str, ...]
    resolved_ip: str


ResolverFn = Callable[[str, int], list[tuple]]


def _default_resolver(hostname: str, port: int) -> list[tuple]:
    return socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)


def is_blocked_ip(ip_str: str) -> bool:
    """Return True for any non-public IPv4/IPv6 address (incl. IPv4-mapped IPv6)."""
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def redact_headers(headers: Iterable[tuple[str, str]] | dict[str, str]) -> dict[str, str]:
    items = headers.items() if hasattr(headers, "items") else headers
    redacted: dict[str, str] = {}
    for key, value in items:
        if key.lower() in REDACTED_HEADER_NAMES:
            redacted[key.lower()] = "[REDACTED]"
        else:
            redacted[key.lower()] = value
    return redacted


def validate_url_syntax(url: str) -> tuple[str, str, int]:
    """Validate URL scheme/host/userinfo and return (normalized_url, hostname, port)."""
    if not url or not isinstance(url, str):
        raise SSRFError("URL must be a non-empty string.")
    if any(ch in url for ch in ("\r", "\n", "\x00")):
        raise SSRFError("URL contains control characters.")

    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFError(f"Disallowed URL scheme: {scheme!r}.")
    if not parts.hostname:
        raise SSRFError("URL missing hostname.")
    if parts.username or parts.password:
        raise SSRFError("URLs containing embedded credentials are disallowed.")

    hostname = parts.hostname.lower().rstrip(".")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".local"):
        raise SSRFError(f"Blocked internal hostname: {hostname!r}.")

    port = parts.port or (443 if scheme == "https" else 80)
    normalized = urlunsplit((scheme, parts.netloc, parts.path or "/", parts.query, ""))
    return normalized, hostname, port


def resolve_and_validate_host(
    url: str,
    *,
    resolver: ResolverFn | None = None,
) -> tuple[str, str]:
    """Validate URL syntax, resolve DNS, reject any non-public IP (IPv4 & IPv6)."""
    normalized, hostname, port = validate_url_syntax(url)
    resolve = resolver or _default_resolver

    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if is_blocked_ip(str(ip_obj)):
            raise SSRFError(f"Blocked non-public IP address: {hostname}.")
        return normalized, str(ip_obj)

    try:
        addrinfo = resolve(hostname, port)
    except socket.gaierror as exc:
        raise SSRFError(f"DNS resolution failed for {hostname}: {exc}") from exc

    if not addrinfo:
        raise SSRFError(f"DNS resolution returned no addresses for {hostname}.")

    resolved_ips: list[str] = []
    for entry in addrinfo:
        ip_str = entry[4][0]
        if is_blocked_ip(ip_str):
            raise SSRFError(f"Hostname {hostname} resolved to blocked IP {ip_str}.")
        resolved_ips.append(ip_str)

    return normalized, resolved_ips[0]


def _pin_url_to_ip(validated_url: str, resolved_ip: str) -> tuple[str, str, str]:
    """Rewrite URL authority to connect directly to `resolved_ip` (prevents DNS rebinding).

    Returns (pinned_url, host_header_value, original_hostname).
    """
    parts = urlsplit(validated_url)
    hostname = (parts.hostname or "").lower().rstrip(".")
    ip_host = f"[{resolved_ip}]" if ":" in resolved_ip else resolved_ip
    default_port = 443 if parts.scheme == "https" else 80
    if parts.port and parts.port != default_port:
        pinned_netloc = f"{ip_host}:{parts.port}"
        host_header = f"{hostname}:{parts.port}"
    else:
        pinned_netloc = ip_host
        host_header = hostname
    pinned_url = urlunsplit((parts.scheme, pinned_netloc, parts.path or "/", parts.query, ""))
    return pinned_url, host_header, hostname


def _normalize_content_type(raw_header: str | None) -> str:
    if not raw_header:
        return ""
    return raw_header.split(";", 1)[0].strip().lower()


async def safe_http_fetch(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    params: dict | None = None,
    json_body: dict | None = None,
    files: dict | None = None,
    timeout_seconds: float = 20.0,
    max_bytes: int = 5 * 1024 * 1024,
    max_redirects: int = 3,
    allowed_content_types: frozenset[str] = DEFAULT_ALLOWED_CONTENT_TYPES,
    resolver: ResolverFn | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    pin_ip: bool = True,
) -> SafeFetchResult:
    """Perform an SSRF-protected HTTP request with IP pinning (DNS rebinding safe).

    When `pin_ip=True` (default for real network fetches), the socket connects
    directly to the validated IP address with `Host` and TLS `sni_hostname` set to
    the original hostname, so HTTP clients cannot perform a second unvalidated DNS
    lookup between validation and connection.
    """
    current_url = url
    redirect_chain: list[str] = []

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds),
        follow_redirects=False,
        transport=transport,
    ) as client:
        for _hop in range(max_redirects + 1):
            validated_url, resolved_ip = resolve_and_validate_host(current_url, resolver=resolver)

            req_headers = dict(headers or {})
            req_url = validated_url
            extensions: dict = {}

            if pin_ip and transport is None:
                req_url, host_header, orig_hostname = _pin_url_to_ip(validated_url, resolved_ip)
                # Preserve caller-supplied Host header if present (e.g. USAJOBS)
                if not any(k.lower() == "host" for k in req_headers):
                    req_headers["Host"] = host_header
                if validated_url.startswith("https://"):
                    extensions["sni_hostname"] = orig_hostname

            req_kwargs: dict = {"headers": req_headers}
            if extensions:
                req_kwargs["extensions"] = extensions
            if _hop == 0:
                if params is not None:
                    req_kwargs["params"] = params
                if json_body is not None:
                    req_kwargs["json"] = json_body
                if files is not None:
                    req_kwargs["files"] = files

            async with client.stream(method if _hop == 0 else "GET", req_url, **req_kwargs) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location")
                    if not location:
                        raise SSRFError("Redirect response missing Location header.")
                    if len(redirect_chain) >= max_redirects:
                        raise SSRFError(f"Exceeded maximum redirect limit ({max_redirects}).")
                    next_url = urljoin(validated_url, location)
                    redirect_chain.append(validated_url)
                    current_url = next_url
                    continue

                content_type = _normalize_content_type(resp.headers.get("content-type"))
                if allowed_content_types and content_type not in allowed_content_types:
                    raise DisallowedContentTypeError(
                        f"Disallowed Content-Type {content_type!r} from {validated_url}."
                    )

                content_length = resp.headers.get("content-length")
                if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                    raise ResponseLimitError(
                        f"Response Content-Length {content_length} exceeds limit {max_bytes}."
                    )

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise ResponseLimitError(f"Response body exceeded limit {max_bytes} bytes.")
                    chunks.append(chunk)

                return SafeFetchResult(
                    final_url=validated_url,
                    status_code=resp.status_code,
                    content_type=content_type,
                    body=b"".join(chunks),
                    headers=redact_headers(resp.headers),
                    redirect_chain=tuple(redirect_chain),
                    resolved_ip=resolved_ip,
                )

    raise SSRFError(f"Exceeded maximum redirect limit ({max_redirects}).")
