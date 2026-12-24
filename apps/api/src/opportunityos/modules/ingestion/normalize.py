import hashlib
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from opportunityos.modules.ingestion.standards import (
    is_valid_country_code,
    is_valid_currency_code,
)

_TRACKING_PARAM_PREFIXES = ("utm_", "ref", "fbclid", "gclid", "mc_", "yclid")
_WHITESPACE_RE = re.compile(r"\s+")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_whitespace(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", text).strip()
    return cleaned or None


def canonicalize_url(url: str | None) -> str | None:
    """Normalize HTTP(S) URL and strip tracking query parameters."""
    if not url or not isinstance(url, str):
        return None
    raw = url.strip()
    parts = urlsplit(raw)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return None

    scheme = parts.scheme.lower()
    host = parts.hostname.lower().rstrip(".")
    port = parts.port
    netloc = f"{host}:{port}" if port and port not in (80, 443) else host
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]

    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
    ]
    filtered_query.sort()
    query = urlencode(filtered_query)

    return urlunsplit((scheme, netloc, path, query, ""))


def normalize_country_code(value: str | None) -> str | None:
    if not value:
        return None
    code = value.strip().upper()
    if is_valid_country_code(code):
        return code
    return None


def normalize_currency_code(value: str | None) -> str | None:
    if not value:
        return None
    code = value.strip().upper()
    if is_valid_currency_code(code):
        return code
    return None


def normalize_decimal(value: str | int | float | Decimal | None) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    raw = str(value).strip().replace(",", "")
    if not raw:
        return None
    try:
        dec = Decimal(raw)
    except InvalidOperation:
        return None
    return dec if dec >= 0 else None


def normalize_datetime_utc(value: str | datetime | None) -> tuple[datetime | None, str | None]:
    """Parse ISO-8601 date/datetime to UTC while preserving original timezone hint."""
    if value is None:
        return None, None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC), "UTC"
        tz_hint = str(value.tzinfo)
        return value.astimezone(UTC), tz_hint

    raw = value.strip()
    if not raw:
        return None, None

    candidate = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None, None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC), None
    tz_hint = "UTC" if raw.upper().endswith("Z") else str(parsed.tzinfo)
    return parsed.astimezone(UTC), tz_hint
