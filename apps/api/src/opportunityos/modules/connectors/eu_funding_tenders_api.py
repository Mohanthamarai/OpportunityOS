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
from opportunityos.modules.intelligence.language import normalize_bcp47_tag

EU_SEDIA_SEARCH_URL = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
EU_STATUS_LABELS = {
    "31094501": "forthcoming",
    "31094502": "open",
    "31094503": "closed",
}


def _first_val(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


class EuFundingTendersConnector(BaseConnector):
    """EU Funding & Tenders Portal (SEDIA Search API) connector.

    Uses multipart/form-data JSON parts with explicit `application/json` MIME type
    as required by the EU search API gateway.
    """

    connector_key = "eu_funding_tenders_api"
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
        return [self.config.base_url or EU_SEDIA_SEARCH_URL]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        search_url = self.config.base_url or EU_SEDIA_SEARCH_URL
        page_size = int(self.config.options.get("page_size", 25))
        page_number = int(cursor) if cursor and cursor.isdigit() else 1
        text_query = str(self.config.options.get("text", "*"))

        must_clauses: list[dict[str, Any]] = []
        if self.config.options.get("grants_only", True):
            must_clauses.append({"terms": {"type": ["1", "0"]}})
        statuses = self.config.options.get("status_codes", ["31094501", "31094502"])
        if statuses:
            must_clauses.append({"terms": {"status": statuses}})

        query_payload = {"bool": {"must": must_clauses}} if must_clauses else {"match_all": {}}
        sort_payload = {"order": "DESC", "field": "deadlineDate"}

        # Explicit application/json MIME type per multipart part (prevents HTTP 500)
        files = {
            "query": ("blob", json.dumps(query_payload).encode("utf-8"), "application/json"),
            "sort": ("blob", json.dumps(sort_payload).encode("utf-8"), "application/json"),
        }
        params = {
            "apiKey": "SEDIA",
            "text": text_query,
            "pageSize": page_size,
            "pageNumber": page_number,
        }

        try:
            res = await safe_http_fetch(
                search_url,
                method="POST",
                params=params,
                files=files,
                headers={"Accept": "application/json"},
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"EU SEDIA request failed: {exc}") from exc

        if res.status_code == 429:
            raise RateLimitError("EU SEDIA rate limit hit.", retry_after_seconds=60.0)
        if res.status_code >= 500:
            raise TransientNetworkError(f"EU SEDIA server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"EU SEDIA unexpected HTTP {res.status_code}.")

        try:
            parsed = json.loads(res.body.decode("utf-8"))
            total = int(parsed.get("totalResults") or 0)
            if page_number * page_size < total:
                self._next_cursor = str(page_number + 1)
            else:
                self._next_cursor = None
        except Exception:
            self._next_cursor = None

        return [
            RawFetchPayload(
                source_id=self.config.source_id,
                source_url=search_url,
                canonical_url=canonicalize_url(search_url) or search_url,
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
            raise MalformedResponseError(f"Invalid EU SEDIA JSON: {exc}") from exc

        results = doc.get("results")
        if not isinstance(results, list):
            raise MalformedResponseError("EU SEDIA response missing 'results' list.")

        records: list[ParsedRecord] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
            identifier = normalize_whitespace(_first_val(meta.get("identifier")))
            ref = identifier or normalize_whitespace(item.get("reference"))
            portal_url = normalize_whitespace(_first_val(meta.get("portalURL"))) or (
                f"https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{ref.lower()}"
                if ref
                else payload.source_url
            )
            records.append(
                ParsedRecord(
                    external_id=ref,
                    source_url=portal_url,
                    raw_fields={"result": item, "metadata": meta},
                )
            )
        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        item = record.raw_fields.get("result") or {}
        meta = record.raw_fields.get("metadata") or {}

        title = (
            normalize_whitespace(_first_val(meta.get("title")))
            or normalize_whitespace(item.get("summary"))
            or ""
        )
        raw_deadline = _first_val(meta.get("deadlineDate"))
        deadline_at, tz_hint = normalize_datetime_utc(
            str(raw_deadline) if raw_deadline is not None else None
        )
        raw_status = str(_first_val(meta.get("status")) or "").strip() or None
        status_label = EU_STATUS_LABELS.get(raw_status, raw_status) if raw_status else None
        budget = normalize_decimal(_first_val(meta.get("budget")))
        canon_url = canonicalize_url(record.source_url) or record.source_url

        raw_lang = _first_val(meta.get("language"))
        return NormalizedCandidate(
            source_id=payload.source_id,
            external_id=record.external_id,
            original_url=record.source_url,
            canonical_url=canon_url,
            content_hash=payload.content_hash,
            connector_version=self.connector_version,
            parser_version=self.parser_version,
            title=title,
            summary=normalize_whitespace(item.get("summary")),
            organizer_name="European Commission",
            official_url=canon_url,
            application_url=canon_url,
            category_slugs=list(self.config.default_category_slugs or ("grant",)),
            language_code=self._normalize_language(raw_lang),
            region="Europe",
            deadline_at=deadline_at,
            original_deadline_text=str(raw_deadline) if raw_deadline is not None else None,
            timezone_hint=tz_hint,
            reward_amount_max=budget,
            reward_currency="EUR" if budget is not None else None,
            source_external_status=status_label,
            raw_metadata={
                "identifier": record.external_id,
                "raw_language": str(raw_lang) if raw_lang is not None else None,
                "programme": meta.get("frameworkProgramme") or meta.get("programme"),
                "types_of_action": meta.get("typesOfAction"),
                "raw_status_code": raw_status,
            },
        )

    @staticmethod
    def _normalize_language(raw: object) -> str | None:
        if not raw:
            return None
        try:
            return normalize_bcp47_tag(str(raw))
        except ValueError:
            return None

    async def health_check(self) -> ConnectorHealth:
        try:
            self.validate_permission()
            res = await safe_http_fetch(
                self.config.base_url or EU_SEDIA_SEARCH_URL,
                method="POST",
                params={"apiKey": "SEDIA", "text": "*", "pageSize": 1, "pageNumber": 1},
                files={"query": ("blob", b'{"match_all":{}}', "application/json")},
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
