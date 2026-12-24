import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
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
    normalize_whitespace,
    sha256_bytes,
)

_ATOM_NS = "http://www.w3.org/2005/Atom"


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _parse_feed_date(value: str | None) -> tuple[datetime | None, str | None, str | None]:
    if not value or not value.strip():
        return None, None, None
    raw = value.strip()
    dt, tz_hint = normalize_datetime_utc(raw)
    if dt is not None:
        return dt, tz_hint, raw
    try:
        parsed = parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC), None, raw
        return parsed.astimezone(UTC), str(parsed.tzinfo), raw
    except (TypeError, ValueError):
        return None, None, raw


def _safe_parse_xml(raw_bytes: bytes) -> ET.Element:
    head = raw_bytes[:8192].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise MalformedResponseError("Unsafe XML rejected (DOCTYPE/ENTITY disallowed).")
    try:
        return ET.fromstring(raw_bytes)
    except ET.ParseError as exc:
        raise MalformedResponseError(f"Invalid RSS/Atom XML: {exc}") from exc


class RssAtomConnector(BaseConnector):
    """RSS 2.0 and Atom feed connector with conditional GET (ETag / Last-Modified)."""

    connector_key = "rss_atom"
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
        headers = {"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"}
        if self.config.options.get("etag"):
            headers["If-None-Match"] = str(self.config.options["etag"])
        if self.config.options.get("last_modified"):
            headers["If-Modified-Since"] = str(self.config.options["last_modified"])

        try:
            res = await safe_http_fetch(
                self.config.base_url,
                method="GET",
                headers=headers,
                timeout_seconds=self.config.timeout_seconds,
                max_bytes=self.config.max_response_bytes,
                transport=self._transport,
                resolver=self._resolver,
            )
        except httpx.RequestError as exc:
            raise TransientNetworkError(f"RSS/Atom fetch failed: {exc}") from exc

        if res.status_code == 304:
            self._next_cursor = None
            return []
        if res.status_code == 429:
            raise RateLimitError("Feed rate limit hit.")
        if res.status_code >= 500:
            raise TransientNetworkError(f"Feed server error HTTP {res.status_code}.")
        if res.status_code != 200:
            raise MalformedResponseError(f"Feed unexpected HTTP {res.status_code}.")

        self._next_cursor = None
        return [
            RawFetchPayload(
                source_id=self.config.source_id,
                source_url=res.final_url,
                canonical_url=canonicalize_url(res.final_url) or res.final_url,
                fetched_at=datetime.now(UTC),
                content_type=res.content_type or "application/xml",
                raw_bytes=res.body,
                content_hash=sha256_bytes(res.body),
                http_status=res.status_code,
                response_headers=res.headers,
                etag=res.headers.get("etag"),
                last_modified=res.headers.get("last-modified"),
            )
        ]

    def parse(self, payload: RawFetchPayload) -> list[ParsedRecord]:
        root = _safe_parse_xml(payload.raw_bytes)
        root_name = _strip_ns(root.tag)
        records: list[ParsedRecord] = []

        if root_name == "rss" or root.find("channel") is not None:
            found_channel = root.find("channel")
            channel = found_channel if found_channel is not None else root
            for item in channel.findall("item"):
                raw: dict[str, Any] = {}
                for child in item:
                    name = _strip_ns(child.tag)
                    if child.text and child.text.strip():
                        raw[name] = child.text.strip()
                link = raw.get("link") or payload.source_url
                guid = raw.get("guid") or link
                records.append(ParsedRecord(external_id=guid, source_url=link, raw_fields=raw))
        elif root_name == "feed":
            entries = root.findall(f"{{{_ATOM_NS}}}entry") or root.findall("entry")
            for entry in entries:
                raw = {}
                link: str | None = None
                for child in entry:
                    name = _strip_ns(child.tag)
                    if name == "link":
                        href = child.attrib.get("href")
                        rel = child.attrib.get("rel", "alternate")
                        if href and (link is None or rel == "alternate"):
                            link = href.strip()
                    elif child.text and child.text.strip():
                        raw[name] = child.text.strip()
                final_link = link or payload.source_url
                entry_id = raw.get("id") or final_link
                records.append(
                    ParsedRecord(external_id=entry_id, source_url=final_link, raw_fields=raw)
                )
        else:
            raise MalformedResponseError(f"Unsupported XML feed root element: {root.tag!r}.")

        return records

    def normalize(self, record: ParsedRecord, payload: RawFetchPayload) -> NormalizedCandidate:
        fields = record.raw_fields
        title = normalize_whitespace(fields.get("title")) or ""
        summary = normalize_whitespace(fields.get("description") or fields.get("summary"))
        description = normalize_whitespace(fields.get("content") or fields.get("encoded"))
        published_at, pub_tz, raw_pub = _parse_feed_date(
            fields.get("pubdate") or fields.get("published") or fields.get("updated")
        )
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
            summary=summary,
            description=description,
            organizer_name=normalize_whitespace(fields.get("author") or fields.get("creator")),
            official_url=canon_url,
            category_slugs=list(self.config.default_category_slugs),
            # Never invent a deadline from pubDate; preserve pubDate in starts_at/metadata
            deadline_at=None,
            timezone_hint=pub_tz,
            raw_metadata={
                "published_at_utc": published_at.isoformat() if published_at else None,
                "original_published_text": raw_pub,
                "feed_category": fields.get("category"),
            },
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
