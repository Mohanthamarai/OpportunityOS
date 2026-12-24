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

GRANTS_SEARCH_URL = "https://api.grants.gov/v1/api/search2"
GRANTS_DETAIL_URL = "https://api.grants.gov/v1/api/fetchOpportunity"


def _parse_grants_date(value: Any) -> tuple[datetime | None, str | None, str | None]:
    if not value or not isinstance(value, str):
        return None, None, None
    raw = value.strip()
    if not raw:
        return None, None, None
    # Grants.gov commonly uses MM/DD/YYYY in search2 responses
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw, fmt).replace(tzinfo=UTC)
            return dt, "UTC", raw
        except ValueError:
            continue
    dt, tz_hint = normalize_datetime_utc(raw)
    return dt, tz_hint, raw


class GrantsGovConnector(BaseConnector):
    """Official Grants.gov REST API connector (search2 + optional fetchOpportunity)."""

    connector_key = "grants_gov_api"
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
        return [self.config.base_url or GRANTS_SEARCH_URL]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        search_url = self.config.base_url or GRANTS_SEARCH_URL
        rows = int(self.config.options.get("rows", 25))
        start_record = int(cursor) if cursor and cursor.isdigit() else 0

        body: dict[str, Any] = {
            "oppStatuses": self.config.options.get("opp_statuses", "forecasted|posted"),
            "rows": rows,
            "startRecordNum": start_record,
        }
        if self.config.options.get("keyword"):
            body["keyword"] = self.config.options["keyword"]
        if self.config.options.get("agencies"):
            body["agencies"] = self.config.options["agencies"]
        if self.config.options.get("funding_categories"):
            body["fundingCategories"] = self.config.options["funding_categories"]

        try:
            res = await safe_http_fetch(
                search_url,
                method="POST",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                json_body=body,
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"Grants.gov request failed: {exc}") from exc

        if res.status_code == 429:
            retry_after = res.headers.get("retry-after")
            raise RateLimitError(
                "Grants.gov rate limit hit.",
                retry_after_seconds=float(retry_after)
                if retry_after and retry_after.isdigit()
                else 60.0,
            )
        if res.status_code >= 500:
            raise TransientNetworkError(f"Grants.gov server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"Grants.gov unexpected HTTP {res.status_code}.")

        # Inspect pagination cursor
        try:
            parsed = json.loads(res.body.decode("utf-8"))
            hit_count = int((parsed.get("data") or {}).get("hitCount") or 0)
            if start_record + rows < hit_count:
                self._next_cursor = str(start_record + rows)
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
            raise MalformedResponseError(f"Invalid Grants.gov JSON: {exc}") from exc

        data = doc.get("data")
        if not isinstance(data, dict):
            raise MalformedResponseError("Grants.gov response missing 'data' object.")
        opp_hits = data.get("oppHits")
        if not isinstance(opp_hits, list):
            raise MalformedResponseError("Grants.gov response missing 'oppHits' list.")

        records: list[ParsedRecord] = []
        for item in opp_hits:
            if not isinstance(item, dict):
                continue
            ext_id = str(item.get("id") or item.get("number") or "").strip() or None
            detail_url = (
                f"https://www.grants.gov/search-results-detail/{item['id']}"
                if item.get("id")
                else payload.source_url
            )
            records.append(
                ParsedRecord(
                    external_id=ext_id,
                    source_url=detail_url,
                    raw_fields=item,
                )
            )
        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        fields = record.raw_fields
        title = normalize_whitespace(fields.get("title")) or ""
        starts_at, _s_tz, _s_raw = _parse_grants_date(fields.get("openDate"))
        deadline_at, tz_hint, raw_deadline = _parse_grants_date(fields.get("closeDate"))
        reward_min = normalize_decimal(fields.get("awardFloor"))
        reward_max = normalize_decimal(fields.get("awardCeiling"))
        agency = normalize_whitespace(fields.get("agency") or fields.get("agencyCode"))
        opp_status = normalize_whitespace(fields.get("oppStatus"))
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
            summary=normalize_whitespace(fields.get("synopsis")),
            organizer_name=agency,
            official_url=canon_url,
            application_url=canon_url if fields.get("id") else None,
            category_slugs=list(self.config.default_category_slugs or ("grant",)),
            language_code="en",
            country_code="US",
            starts_at=starts_at,
            deadline_at=deadline_at,
            original_deadline_text=raw_deadline,
            timezone_hint=tz_hint,
            reward_amount_min=reward_min,
            reward_amount_max=reward_max,
            reward_currency="USD" if (reward_min is not None or reward_max is not None) else None,
            eligibility_summary=normalize_whitespace(fields.get("eligibility")),
            source_external_status=opp_status,
            raw_metadata={
                "opp_number": fields.get("number"),
                "agency_code": fields.get("agencyCode"),
                "doc_type": fields.get("docType"),
                "aln_list": fields.get("alnist") or fields.get("alnList"),
            },
        )

    async def fetch_detail(self, opportunity_id: str) -> RawFetchPayload | None:
        """Fetch full opportunity detail via official Grants.gov `fetchOpportunity` API.

        Returns None when the detail record is missing/unavailable (404 or empty `data`),
        preserving provenance and never inventing fields.
        """
        self.validate_permission()
        opp_id = str(opportunity_id or "").strip()
        if not opp_id:
            raise MalformedResponseError("opportunity_id must be a non-empty string.")

        detail_endpoint = str(self.config.options.get("detail_url", GRANTS_DETAIL_URL))
        body_id: int | str = int(opp_id) if opp_id.isdigit() else opp_id
        try:
            res = await safe_http_fetch(
                detail_endpoint,
                method="POST",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                json_body={"opportunityId": body_id},
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"Grants.gov detail request failed: {exc}") from exc

        if res.status_code == 404:
            return None
        if res.status_code == 429:
            retry_after = res.headers.get("retry-after")
            raise RateLimitError(
                "Grants.gov detail rate limit hit.",
                retry_after_seconds=float(retry_after)
                if retry_after and retry_after.isdigit()
                else 60.0,
            )
        if res.status_code >= 500:
            raise TransientNetworkError(f"Grants.gov detail HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"Grants.gov detail unexpected HTTP {res.status_code}.")

        try:
            doc = json.loads(res.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MalformedResponseError(f"Invalid Grants.gov detail JSON: {exc}") from exc

        data = doc.get("data")
        if data is None:
            return None
        if not isinstance(data, dict):
            raise MalformedResponseError("Grants.gov detail 'data' must be an object.")

        source_url = f"https://www.grants.gov/search-results-detail/{opp_id}"
        return RawFetchPayload(
            source_id=self.config.source_id,
            source_url=source_url,
            canonical_url=canonicalize_url(source_url) or source_url,
            fetched_at=datetime.now(UTC),
            content_type=res.content_type or "application/json",
            raw_bytes=res.body,
            content_hash=sha256_bytes(res.body),
            http_status=res.status_code,
            response_headers=res.headers,
            etag=res.headers.get("etag"),
            last_modified=res.headers.get("last-modified"),
            external_id=opp_id,
        )

    async def health_check(self) -> ConnectorHealth:
        try:
            self.validate_permission()
            res = await safe_http_fetch(
                self.config.base_url or GRANTS_SEARCH_URL,
                method="POST",
                headers={"Content-Type": "application/json"},
                json_body={"oppStatuses": "posted", "rows": 1},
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
