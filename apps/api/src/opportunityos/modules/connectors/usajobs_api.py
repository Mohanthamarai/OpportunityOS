import json
import os
from datetime import UTC, datetime
from typing import Any

import httpx

from opportunityos.core.ssrf import ResolverFn, safe_http_fetch
from opportunityos.modules.connectors.base import (
    AuthConfigurationError,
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

USAJOBS_SEARCH_URL = "https://data.usajobs.gov/api/search"
USAJOBS_MAX_PER_PAGE = 500
USAJOBS_MAX_TOTAL_RESULTS = 10000


class UsaJobsConnector(BaseConnector):
    """Official USAJOBS Search API connector (scoped to student/early-career tracks).

    Requires environment variables:
      - `config.auth_env_key` (default: USAJOBS_API_KEY)
      - `config.options['user_agent_env_key']` (default: USAJOBS_USER_AGENT)
    """

    connector_key = "usajobs_api"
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

    def _build_auth_headers(self) -> dict[str, str]:
        key_env = self.config.auth_env_key or "USAJOBS_API_KEY"
        ua_env = str(self.config.options.get("user_agent_env_key", "USAJOBS_USER_AGENT"))
        api_key = os.environ.get(key_env)
        user_agent = os.environ.get(ua_env)
        if not api_key or not user_agent:
            raise AuthConfigurationError(
                f"USAJOBS credentials missing in env vars ({key_env}, {ua_env})."
            )
        return {
            "Host": "data.usajobs.gov",
            "User-Agent": user_agent,
            "Authorization-Key": api_key,
            "Accept": "application/json",
        }

    async def discover(self) -> list[str]:
        return [self.config.base_url or USAJOBS_SEARCH_URL]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        headers = self._build_auth_headers()
        search_url = self.config.base_url or USAJOBS_SEARCH_URL

        page = int(cursor) if cursor and cursor.isdigit() else 1
        per_page = min(USAJOBS_MAX_PER_PAGE, int(self.config.options.get("results_per_page", 25)))
        params: dict[str, Any] = {
            "Page": page,
            "ResultsPerPage": per_page,
            # Restrict initially to student / early-career opportunities
            "HiringPath": self.config.options.get("hiring_path", "student"),
        }
        if self.config.options.get("keyword"):
            params["Keyword"] = self.config.options["keyword"]
        if self.config.options.get("date_posted") is not None:
            params["DatePosted"] = min(60, max(0, int(self.config.options["date_posted"])))

        try:
            res = await safe_http_fetch(
                search_url,
                method="GET",
                headers=headers,
                params=params,
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"USAJOBS request failed: {exc}") from exc

        if res.status_code in {401, 403}:
            raise AuthConfigurationError(f"USAJOBS authentication failed (HTTP {res.status_code}).")
        if res.status_code == 429:
            raise RateLimitError("USAJOBS rate limit hit.", retry_after_seconds=60.0)
        if res.status_code >= 500:
            raise TransientNetworkError(f"USAJOBS server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"USAJOBS unexpected HTTP {res.status_code}.")

        try:
            doc = json.loads(res.body.decode("utf-8"))
            total_all = int((doc.get("SearchResult") or {}).get("SearchResultCountAll") or 0)
            capped_total = min(total_all, USAJOBS_MAX_TOTAL_RESULTS)
            if page * per_page < capped_total:
                self._next_cursor = str(page + 1)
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
            raise MalformedResponseError(f"Invalid USAJOBS JSON: {exc}") from exc

        sr = doc.get("SearchResult")
        if not isinstance(sr, dict):
            raise MalformedResponseError("USAJOBS response missing 'SearchResult' object.")
        items = sr.get("SearchResultItems")
        if not isinstance(items, list):
            raise MalformedResponseError("USAJOBS response missing 'SearchResultItems' list.")

        records: list[ParsedRecord] = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            desc = entry.get("MatchedObjectDescriptor")
            if not isinstance(desc, dict):
                continue
            ext_id = (
                str(entry.get("MatchedObjectId") or desc.get("PositionID") or "").strip() or None
            )
            uri = normalize_whitespace(desc.get("PositionURI")) or payload.source_url
            records.append(
                ParsedRecord(
                    external_id=ext_id,
                    source_url=uri,
                    raw_fields={"matched_id": ext_id, "descriptor": desc},
                )
            )
        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        desc = record.raw_fields.get("descriptor") or {}
        title = normalize_whitespace(desc.get("PositionTitle")) or ""
        starts_at, _s_tz = normalize_datetime_utc(desc.get("PositionStartDate"))
        raw_end = desc.get("PositionEndDate")
        deadline_at, tz_hint = normalize_datetime_utc(raw_end)

        remuneration = desc.get("PositionRemuneration") or []
        first_rem = remuneration[0] if isinstance(remuneration, list) and remuneration else {}
        min_pay = normalize_decimal(first_rem.get("MinimumRange"))
        max_pay = normalize_decimal(first_rem.get("MaximumRange"))
        interval = normalize_whitespace(first_rem.get("RateIntervalCode"))

        locations = desc.get("PositionLocation") or []
        first_loc = locations[0] if isinstance(locations, list) and locations else {}
        city = normalize_whitespace(first_loc.get("CityName"))
        region = normalize_whitespace(first_loc.get("CountrySubDivisionCode"))

        apply_uris = desc.get("ApplyURI") or []
        apply_url = (
            normalize_whitespace(apply_uris[0])
            if isinstance(apply_uris, list) and apply_uris
            else None
        )

        user_area = (desc.get("UserArea") or {}).get("Details") or {}
        hiring_paths = user_area.get("HiringPath")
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
            summary=normalize_whitespace(
                desc.get("PositionBriefDescription") or user_area.get("JobSummary")
            ),
            organizer_name=normalize_whitespace(
                desc.get("OrganizationName") or desc.get("DepartmentName")
            ),
            official_url=canon_url,
            application_url=canonicalize_url(apply_url) if apply_url else canon_url,
            category_slugs=list(self.config.default_category_slugs or ("internship",)),
            language_code="en",
            country_code="US",
            region=region,
            city=city,
            starts_at=starts_at,
            deadline_at=deadline_at,
            original_deadline_text=str(raw_end) if raw_end else None,
            timezone_hint=tz_hint,
            reward_amount_min=min_pay,
            reward_amount_max=max_pay,
            reward_currency="USD" if (min_pay is not None or max_pay is not None) else None,
            reward_interval=interval,
            raw_metadata={
                "position_id": desc.get("PositionID"),
                "department_name": desc.get("DepartmentName"),
                "position_schedule": desc.get("PositionSchedule"),
                "hiring_path": hiring_paths,
                "original_classification": "usajobs_position",
            },
        )

    async def health_check(self) -> ConnectorHealth:
        try:
            self.validate_permission()
            headers = self._build_auth_headers()
            res = await safe_http_fetch(
                self.config.base_url or USAJOBS_SEARCH_URL,
                method="GET",
                headers=headers,
                params={"Page": 1, "ResultsPerPage": 1},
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
