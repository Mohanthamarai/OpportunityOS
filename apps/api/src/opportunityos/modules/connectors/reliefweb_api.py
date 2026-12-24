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
    normalize_country_code,
    normalize_datetime_utc,
    normalize_whitespace,
    sha256_bytes,
)

RELIEFWEB_BASE_URL = "https://api.reliefweb.int/v2"
# Exact ReliefWeb v2 /jobs Read API `type.name` taxonomy values permitted for ingestion.
_ALLOWED_JOB_TYPE_NAMES = frozenset({"internship", "volunteer opportunity"})
_DEFAULT_JOB_TYPE_VALUES = ("Internship", "Volunteer Opportunity")


def _extract_job_type_names(fields: dict[str, Any]) -> list[str]:
    """Read ReliefWeb /v2/jobs Read API `fields.type` entries (NOT Publish API `job_type`)."""
    raw_types = fields.get("type")
    if not isinstance(raw_types, list):
        return []
    names: list[str] = []
    for entry in raw_types:
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            cleaned = entry["name"].strip()
            if cleaned:
                names.append(cleaned)
    return names


def _extract_source_name(fields: dict[str, Any]) -> str | None:
    sources = fields.get("source")
    if isinstance(sources, list) and sources:
        first = sources[0]
        if isinstance(first, dict):
            return normalize_whitespace(first.get("name"))
    return None


def _extract_country_code(fields: dict[str, Any]) -> str | None:
    countries = fields.get("country")
    if isinstance(countries, list) and countries:
        first = countries[0]
        if isinstance(first, dict):
            return normalize_country_code(first.get("iso3")[:2] if first.get("iso3") else None)
    return None


class ReliefWebConnector(BaseConnector):
    """Official ReliefWeb API v2 connector supporting `/v2/training` and filtered `/v2/jobs`.

    Requires `RELIEFWEB_APPNAME` (or `config.auth_env_key`) with an approved appname.
    General humanitarian employment is strictly excluded from `/v2/jobs`.
    """

    connector_key = "reliefweb_api"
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

    def _mode(self) -> str:
        mode = str(self.config.options.get("resource", "training")).strip().lower()
        return mode if mode in {"training", "jobs"} else "training"

    def _endpoint(self) -> str:
        return self.config.base_url or f"{RELIEFWEB_BASE_URL}/{self._mode()}"

    def _appname(self) -> str:
        env_key = self.config.auth_env_key or "RELIEFWEB_APPNAME"
        val = os.environ.get(env_key, "").strip()
        if not val:
            raise AuthConfigurationError(
                f"ReliefWeb approved appname missing in env var {env_key!r}."
            )
        return val

    async def discover(self) -> list[str]:
        return [self._endpoint()]

    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        self.validate_permission()
        appname = self._appname()
        mode = self._mode()
        limit = min(100, int(self.config.options.get("limit", 25)))
        offset = int(cursor) if cursor and cursor.isdigit() else 0

        body: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "profile": "full",
            "preset": "latest",
        }
        if mode == "jobs":
            # Strictly restrict using ReliefWeb v2 Read API `type.name` taxonomy.
            # Excludes ordinary `Job` and `Consultancy` postings.
            requested = [
                str(t).strip()
                for t in self.config.options.get("job_types", list(_DEFAULT_JOB_TYPE_VALUES))
                if str(t).strip().lower() in _ALLOWED_JOB_TYPE_NAMES
            ]
            if not requested:
                requested = list(_DEFAULT_JOB_TYPE_VALUES)
            body["filter"] = {"field": "type.name", "value": requested, "operator": "OR"}

        url = self._endpoint()
        try:
            res = await safe_http_fetch(
                url,
                method="POST",
                params={"appname": appname},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                json_body=body,
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"ReliefWeb request failed: {exc}") from exc

        if res.status_code == 429:
            raise RateLimitError("ReliefWeb rate limit hit.", retry_after_seconds=60.0)
        if res.status_code in {401, 403}:
            raise AuthConfigurationError(
                f"ReliefWeb auth/appname rejected (HTTP {res.status_code})."
            )
        if res.status_code >= 500:
            raise TransientNetworkError(f"ReliefWeb server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"ReliefWeb unexpected HTTP {res.status_code}.")

        try:
            doc = json.loads(res.body.decode("utf-8"))
            total = int(doc.get("totalCount") or 0)
            self._next_cursor = str(offset + limit) if offset + limit < total else None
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
            raise MalformedResponseError(f"Invalid ReliefWeb JSON: {exc}") from exc

        items = doc.get("data")
        if not isinstance(items, list):
            raise MalformedResponseError("ReliefWeb response missing 'data' list.")

        mode = self._mode()
        records: list[ParsedRecord] = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            fields = entry.get("fields") if isinstance(entry.get("fields"), dict) else {}
            if mode == "jobs":
                # Exact match against ReliefWeb Read API `fields.type[].name`.
                type_names_lower = {n.lower() for n in _extract_job_type_names(fields)}
                if not (type_names_lower & _ALLOWED_JOB_TYPE_NAMES):
                    continue
            ext_id = str(entry.get("id") or fields.get("uuid") or "").strip() or None
            source_url = (
                normalize_whitespace(fields.get("url") or fields.get("event_url"))
                or payload.source_url
            )
            records.append(
                ParsedRecord(
                    external_id=ext_id,
                    source_url=source_url,
                    raw_fields={"id": ext_id, "mode": mode, "fields": fields},
                )
            )
        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        fields = record.raw_fields.get("fields") or {}
        mode = record.raw_fields.get("mode", "training")
        title = normalize_whitespace(fields.get("title")) or ""
        dates = fields.get("date") if isinstance(fields.get("date"), dict) else {}
        if not dates and isinstance(fields.get("dates"), dict):
            dates = fields["dates"]

        raw_deadline = dates.get("closing") or dates.get("registration_deadline")
        deadline_at, tz_hint = normalize_datetime_utc(raw_deadline)
        starts_at, _ = normalize_datetime_utc(dates.get("start"))
        ends_at, _ = normalize_datetime_utc(dates.get("end"))

        raw_cost = str(fields.get("cost") or "").strip().lower() or None
        raw_type_names = _extract_job_type_names(fields)
        type_names_lower = [n.lower() for n in raw_type_names]
        cats: list[str] = list(self.config.default_category_slugs)
        if mode == "jobs" and not cats:
            if "internship" in type_names_lower:
                cats.append("internship")
            if "volunteer opportunity" in type_names_lower:
                cats.append("volunteering")

        fmt_raw = fields.get("format")
        fmt: str | None = None
        if isinstance(fmt_raw, list) and fmt_raw:
            fnames = " ".join(
                str(x.get("name") if isinstance(x, dict) else x).lower() for x in fmt_raw
            )
            if "online" in fnames and "on-site" in fnames:
                fmt = "hybrid"
            elif "online" in fnames:
                fmt = "online"
            elif "on-site" in fnames:
                fmt = "in_person"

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
            description=normalize_whitespace(fields.get("body")),
            organizer_name=_extract_source_name(fields),
            official_url=canon_url,
            application_url=canonicalize_url(fields.get("event_url"))
            if fields.get("event_url")
            else canon_url,
            category_slugs=cats,
            format=fmt,  # type: ignore[arg-type]
            country_code=_extract_country_code(fields),
            starts_at=starts_at,
            ends_at=ends_at,
            deadline_at=deadline_at,
            original_deadline_text=str(raw_deadline) if raw_deadline else None,
            timezone_hint=tz_hint,
            reward_summary=raw_cost,
            source_external_status=f"reliefweb_{mode}",
            raw_metadata={
                "reliefweb_mode": mode,
                "original_job_types": raw_type_names or None,
                "cost": raw_cost,
                "fee_information": fields.get("fee_information"),
                "training_language": fields.get("training_language") or fields.get("language"),
            },
        )

    async def health_check(self) -> ConnectorHealth:
        try:
            self.validate_permission()
            appname = self._appname()
            res = await safe_http_fetch(
                self._endpoint(),
                method="GET",
                params={"appname": appname, "limit": 1},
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
