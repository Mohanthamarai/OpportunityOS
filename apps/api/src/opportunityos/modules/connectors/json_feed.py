import json
from datetime import UTC, datetime
from typing import Any

import httpx

from opportunityos.core.ssrf import ResolverFn, safe_http_fetch
from opportunityos.modules.connectors.base import (
    BaseConnector,
    ConnectorHealth,
    MalformedResponseError,
    NormalizedCandidate,
    ParsedRecord,
    RateLimitError,
    RawFetchPayload,
    SourceConfig,
    TransientNetworkError,
)
from opportunityos.modules.ingestion.normalize import (
    canonicalize_url,
    normalize_country_code,
    normalize_currency_code,
    normalize_datetime_utc,
    normalize_decimal,
    normalize_whitespace,
    sha256_bytes,
)


def _get_path(obj: Any, path: str | None) -> Any:
    """Resolve simple dot-delimited key path (e.g. 'data.items')."""
    if not path:
        return None
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


class JsonFeedConnector(BaseConnector):
    """Generic JSON feed connector using explicit field mapping in `config.options`.

    Required options:
      - `items_path`: dot path to list of items (or omit/`""` if root is a list)
      - `field_map`: dict mapping NormalizedCandidate fields -> source JSON dot paths
    """

    connector_key = "json_feed"
    connector_version = "1.0.0"
    parser_version = "1.0.0"

    def __init__(
        self,
        config: SourceConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: ResolverFn | None = None,
    ) -> None:
        super().__init__(config)
        self._transport = transport
        self._resolver = resolver

    async def discover(self) -> list[str]:
        return [self.config.base_url]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        headers = {"Accept": "application/json"}
        if self.config.options.get("etag"):
            headers["If-None-Match"] = str(self.config.options["etag"])
        if self.config.options.get("last_modified"):
            headers["If-Modified-Since"] = str(self.config.options["last_modified"])

        params: dict[str, Any] | None = None
        cursor_param = self.config.options.get("cursor_param")
        if cursor and cursor_param:
            params = {str(cursor_param): cursor}

        try:
            res = await safe_http_fetch(
                self.config.base_url,
                method="GET",
                headers=headers,
                params=params,
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"JSON feed fetch failed: {exc}") from exc

        if res.status_code == 304:
            self._next_cursor = None
            return []
        if res.status_code == 429:
            raise RateLimitError("JSON feed rate limit hit.")
        if res.status_code >= 500:
            raise TransientNetworkError(f"JSON feed server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"JSON feed unexpected HTTP {res.status_code}.")

        next_cursor_path = self.config.options.get("next_cursor_path")
        try:
            doc = json.loads(res.body.decode("utf-8"))
            nc = _get_path(doc, next_cursor_path) if next_cursor_path else None
            self._next_cursor = str(nc) if nc is not None else None
        except Exception:
            self._next_cursor = None

        return [
            RawFetchPayload(
                source_id=self.config.source_id,
                source_url=res.final_url,
                canonical_url=canonicalize_url(res.final_url) or res.final_url,
                fetched_at=datetime.now(UTC),
                content_type=res.content_type or "application/json",
                raw_bytes=res.body,
                content_hash=sha256_bytes(res.body),
                http_status=res.status_code,
                response_headers=res.headers,
                etag=res.headers.get("etag"),
                last_modified=res.headers.get("last-modified"),
            )
        ]

    def parse(self, payload: RawFetchPayload) -> list[ParsedRecord]:
        try:
            doc = json.loads(payload.raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MalformedResponseError(f"Invalid JSON feed payload: {exc}") from exc

        items_path = self.config.options.get("items_path", "")
        items = _get_path(doc, items_path) if items_path else doc
        if not isinstance(items, list):
            raise MalformedResponseError(
                f"JSON feed path {items_path!r} did not resolve to a list."
            )

        fmap = self.config.options.get("field_map") or {}
        if not isinstance(fmap, dict):
            raise MalformedResponseError("JSON feed 'field_map' must be a dict.")

        records: list[ParsedRecord] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            ext_id = _get_path(item, fmap.get("external_id", "id"))
            url = _get_path(item, fmap.get("url", "url")) or payload.source_url
            records.append(
                ParsedRecord(
                    external_id=str(ext_id).strip() if ext_id is not None else None,
                    source_url=str(url).strip(),
                    raw_fields=item,
                )
            )
        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        fmap = self.config.options.get("field_map") or {}
        raw = record.raw_fields

        def _val(key: str) -> Any:
            return _get_path(raw, fmap.get(key))

        raw_deadline = _val("deadline_at")
        deadline_at, tz_hint = normalize_datetime_utc(
            str(raw_deadline) if raw_deadline is not None else None
        )
        raw_start = _val("starts_at")
        starts_at, _ = normalize_datetime_utc(str(raw_start) if raw_start is not None else None)
        canon_url = canonicalize_url(record.source_url) or record.source_url
        app_url = _val("application_url")

        return NormalizedCandidate(
            source_id=payload.source_id,
            external_id=record.external_id,
            original_url=record.source_url,
            canonical_url=canon_url,
            content_hash=payload.content_hash,
            connector_version=self.connector_version,
            parser_version=self.parser_version,
            title=normalize_whitespace(_val("title")) or "",
            summary=normalize_whitespace(_val("summary")),
            description=normalize_whitespace(_val("description")),
            organizer_name=normalize_whitespace(_val("organizer_name")),
            official_url=canon_url,
            application_url=canonicalize_url(app_url) if isinstance(app_url, str) else None,
            category_slugs=list(self.config.default_category_slugs),
            country_code=normalize_country_code(_val("country_code")),
            starts_at=starts_at,
            deadline_at=deadline_at,
            original_deadline_text=str(raw_deadline) if raw_deadline is not None else None,
            timezone_hint=tz_hint,
            reward_amount_min=normalize_decimal(_val("reward_amount_min")),
            reward_amount_max=normalize_decimal(_val("reward_amount_max")),
            reward_currency=normalize_currency_code(_val("reward_currency")),
            raw_metadata={"mapped_source": "json_feed"},
        )

    async def health_check(self) -> ConnectorHealth:
        try:
            self.validate_permission()
            res = await safe_http_fetch(
                self.config.base_url,
                method="GET",
                timeout_seconds=10.0,
                max_bytes=512 * 1024,
                transport=self._transport,
                resolver=self._resolver,
            )
            return ConnectorHealth(
                healthy=res.status_code in {200, 304},
                status_code=res.status_code,
                message="ok" if res.status_code in {200, 304} else f"HTTP {res.status_code}",
            )
        except Exception as exc:
            return ConnectorHealth(healthy=False, status_code=None, message=str(exc))
