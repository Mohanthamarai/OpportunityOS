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
    normalize_datetime_utc,
    normalize_decimal,
    normalize_whitespace,
    sha256_bytes,
)

UKRI_GTR_AWARDS_URL = "https://gtr.ukri.org/api/v3/awards"


class UkriGtrConnector(BaseConnector):
    """Official UKRI Gateway to Research (GtR) API v3 connector (keyless Open Gov Licence).

    IMPORTANT: GtR awards are **funded/awarded research references**, NOT live open
    applications. Project end dates are NEVER mapped to `deadline_at`, and
    `source_external_status` is explicitly set to `"awarded_reference"`.
    """

    connector_key = "ukri_gtr_api"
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
        return [self.config.base_url or UKRI_GTR_AWARDS_URL]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        url = self.config.base_url or UKRI_GTR_AWARDS_URL
        params: dict[str, Any] = {}
        if self.config.options.get("query"):
            params["query"] = self.config.options["query"]
        if cursor:
            params["page"] = cursor

        try:
            res = await safe_http_fetch(
                url,
                method="GET",
                params=params or None,
                headers={"Accept": "application/json"},
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"UKRI GtR request failed: {exc}") from exc

        if res.status_code == 429:
            raise RateLimitError("UKRI GtR rate limit hit.", retry_after_seconds=60.0)
        if res.status_code >= 500:
            raise TransientNetworkError(f"UKRI GtR server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"UKRI GtR unexpected HTTP {res.status_code}.")

        try:
            doc = json.loads(res.body.decode("utf-8"))
            next_page = doc.get("nextPage") or (doc.get("pagination") or {}).get("nextPage")
            self._next_cursor = str(next_page) if next_page is not None else None
        except Exception:
            self._next_cursor = None

        return [
            RawFetchPayload(
                source_id=self.config.source_id,
                source_url=url,
                canonical_url=canonicalize_url(url) or url,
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
            raise MalformedResponseError(f"Invalid UKRI GtR JSON: {exc}") from exc

        # Support both direct list and wrapped {"awards": [...]} / {"items": [...]}
        items = doc if isinstance(doc, list) else (doc.get("awards") or doc.get("items"))
        if not isinstance(items, list):
            raise MalformedResponseError("UKRI GtR response missing awards list.")

        records: list[ParsedRecord] = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            ext_id = str(entry.get("id") or entry.get("grantReference") or "").strip() or None
            url = normalize_whitespace(entry.get("url")) or (
                f"https://gtr.ukri.org/projects?ref={ext_id}" if ext_id else payload.source_url
            )
            records.append(ParsedRecord(external_id=ext_id, source_url=url, raw_fields=entry))
        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        raw = record.raw_fields
        title = normalize_whitespace(raw.get("title")) or ""
        starts_at, _ = normalize_datetime_utc(raw.get("startDate"))
        ends_at, _ = normalize_datetime_utc(raw.get("endDate"))
        amount = normalize_decimal(raw.get("fundingAmount") or raw.get("amount"))
        canon_url = canonicalize_url(record.source_url) or record.source_url

        return NormalizedCandidate(
            source_id=payload.source_id,
            external_id=record.external_id,
            original_url=record.source_url,
            canonical_url=canon_url,
            content_hash=payload.content_hash,
            connector_version=self.connector_version,
            parser_version=self.parser_version,
            title=title,
            summary=normalize_whitespace(raw.get("abstractText") or raw.get("abstract")),
            organizer_name=normalize_whitespace(raw.get("funder") or "UKRI"),
            official_url=canon_url,
            # Historical awarded reference — NEVER invent application URL or deadline!
            application_url=None,
            category_slugs=list(
                self.config.default_category_slugs or ("research_program", "grant")
            ),
            country_code="GB",
            starts_at=starts_at,
            ends_at=ends_at,
            deadline_at=None,  # NEVER map project endDate to application deadline
            reward_amount_max=amount,
            reward_currency="GBP" if amount is not None else None,
            source_external_status="awarded_reference",
            raw_metadata={
                "grant_reference": raw.get("grantReference"),
                "original_status": raw.get("status"),
                "is_historical_reference": True,
            },
        )

    async def health_check(self) -> ConnectorHealth:
        try:
            self.validate_permission()
            res = await safe_http_fetch(
                self.config.base_url or UKRI_GTR_AWARDS_URL,
                method="GET",
                timeout_seconds=10.0,
                max_bytes=256 * 1024,
                transport=self._transport,
                resolver=self._resolver,
            )
            return ConnectorHealth(
                healthy=res.status_code == 200,
                status_code=res.status_code,
                message="ok" if res.status_code == 200 else f"HTTP {res.status_code}",
            )
        except Exception as exc:
            return ConnectorHealth(healthy=False, status_code=None, message=str(exc))
