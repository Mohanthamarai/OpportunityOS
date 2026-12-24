import json
import socket
from decimal import Decimal

import httpx
import pytest

from opportunityos.core.rate_limit import RedisTokenBucketLimiter
from opportunityos.core.ssrf import _pin_url_to_ip
from opportunityos.modules.connectors.base import (
    AuthConfigurationError,
    MalformedResponseError,
    RateLimitError,
    SourceConfig,
)
from opportunityos.modules.connectors.eu_funding_tenders_api import EuFundingTendersConnector
from opportunityos.modules.connectors.grants_gov_api import GrantsGovConnector
from opportunityos.modules.connectors.json_feed import JsonFeedConnector
from opportunityos.modules.connectors.registry import connector_registry
from opportunityos.modules.connectors.rss_atom import RssAtomConnector
from opportunityos.modules.connectors.usajobs_api import UsaJobsConnector


def _pub_resolver(_host: str, _port: int):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def test_default_registry_contains_all_five_connectors():
    assert {
        "grants_gov_api",
        "eu_funding_tenders_api",
        "usajobs_api",
        "rss_atom",
        "json_feed",
    } <= set(connector_registry.keys())


def test_pin_url_to_ip_ipv4_and_ipv6():
    pinned_v4, host_v4, orig_v4 = _pin_url_to_ip("https://api.grants.gov/v1/api/search2", "1.2.3.4")
    assert pinned_v4 == "https://1.2.3.4/v1/api/search2"
    assert host_v4 == "api.grants.gov"
    assert orig_v4 == "api.grants.gov"

    pinned_v6, host_v6, _ = _pin_url_to_ip(
        "https://example.org:8443/feed", "2606:2800:220:1:248:1893:25c8:1946"
    )
    assert pinned_v6 == "https://[2606:2800:220:1:248:1893:25c8:1946]:8443/feed"
    assert host_v6 == "example.org:8443"


async def test_grants_gov_connector_parse_normalize_and_pagination():
    fixture = {
        "data": {
            "hitCount": 40,
            "oppHits": [
                {
                    "id": "350001",
                    "number": "NSF-27-101",
                    "title": "AI Safety Research Grant",
                    "agency": "National Science Foundation",
                    "agencyCode": "NSF",
                    "openDate": "01/05/2027",
                    "closeDate": None,  # Forecasted grant has NULL closeDate
                    "oppStatus": "forecasted",
                    "awardFloor": 50000,
                    "awardCeiling": 250000,
                }
            ],
        }
    }
    cfg = SourceConfig(
        source_id="src-grants",
        name="Grants.gov",
        connector_key="grants_gov_api",
        connector_type="api",
        base_url="https://api.grants.gov/v1/api/search2",
        permission_status="official_api",
        access_policy_approved=True,
        options={"rows": 25},
    )
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200, headers={"content-type": "application/json"}, content=json.dumps(fixture).encode()
        )
    )
    conn = GrantsGovConnector(cfg, transport=transport, resolver=_pub_resolver)
    payloads = await conn.fetch()
    assert conn.get_next_cursor() == "25"
    records = conn.parse(payloads[0])
    assert len(records) == 1
    cand = conn.validate(conn.normalize(records[0], payloads[0]))
    assert cand.external_id == "350001"
    assert cand.deadline_at is None  # Must stay NULL
    assert cand.reward_amount_min == Decimal("50000")
    assert cand.reward_amount_max == Decimal("250000")
    assert cand.reward_currency == "USD"
    assert cand.source_external_status == "forecasted"


async def test_grants_gov_handles_429_and_malformed_json():
    cfg = SourceConfig(
        source_id="src-grants",
        name="Grants.gov",
        connector_key="grants_gov_api",
        connector_type="api",
        base_url="https://api.grants.gov/v1/api/search2",
        permission_status="official_api",
        access_policy_approved=True,
    )
    conn_429 = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                429, headers={"content-type": "application/json", "Retry-After": "12"}
            )
        ),
        resolver=_pub_resolver,
    )
    with pytest.raises(RateLimitError) as exc:
        await conn_429.fetch()
    assert exc.value.retry_after_seconds == 12.0

    conn_bad = GrantsGovConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, headers={"content-type": "application/json"}, content=b"not-json"
            )
        ),
        resolver=_pub_resolver,
    )
    payloads = await conn_bad.fetch()
    with pytest.raises(MalformedResponseError):
        conn_bad.parse(payloads[0])


async def test_eu_funding_tenders_connector_multipart_and_pagination():
    fixture = {
        "totalResults": 100,
        "results": [
            {
                "reference": "HORIZON-CL4-2027-01",
                "summary": "European AI research call.",
                "metadata": {
                    "identifier": ["HORIZON-CL4-2027-01"],
                    "title": ["Trustworthy AI Research Call"],
                    "status": ["31094502"],
                    "deadlineDate": ["2027-05-15T17:00:00Z"],
                    "budget": ["5000000"],
                    "frameworkProgramme": ["HORIZON"],
                },
            }
        ],
    }
    captured_ct: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        captured_ct.append(req.headers.get("content-type", ""))
        assert "apiKey=SEDIA" in str(req.url)
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=json.dumps(fixture).encode()
        )

    cfg = SourceConfig(
        source_id="src-eu",
        name="EU SEDIA",
        connector_key="eu_funding_tenders_api",
        connector_type="api",
        base_url="https://api.tech.ec.europa.eu/search-api/prod/rest/search",
        permission_status="official_api",
        access_policy_approved=True,
        options={"page_size": 25},
    )
    conn = EuFundingTendersConnector(
        cfg, transport=httpx.MockTransport(handler), resolver=_pub_resolver
    )
    payloads = await conn.fetch()
    assert "multipart/form-data" in captured_ct[0]
    assert conn.get_next_cursor() == "2"
    rec = conn.parse(payloads[0])[0]
    cand = conn.validate(conn.normalize(rec, payloads[0]))
    assert cand.external_id == "HORIZON-CL4-2027-01"
    assert cand.source_external_status == "open"
    assert cand.reward_currency == "EUR"
    assert cand.reward_amount_max == Decimal("5000000")


async def test_usajobs_connector_auth_and_parse(monkeypatch: pytest.MonkeyPatch):
    cfg = SourceConfig(
        source_id="src-usajobs",
        name="USAJOBS",
        connector_key="usajobs_api",
        connector_type="api",
        base_url="https://data.usajobs.gov/api/search",
        permission_status="official_api",
        access_policy_approved=True,
        auth_method="api_key_header",
        auth_env_key="USAJOBS_API_KEY",
    )
    monkeypatch.delenv("USAJOBS_API_KEY", raising=False)
    monkeypatch.delenv("USAJOBS_USER_AGENT", raising=False)

    conn_no_auth = UsaJobsConnector(cfg, resolver=_pub_resolver)
    with pytest.raises(AuthConfigurationError):
        await conn_no_auth.fetch()

    monkeypatch.setenv("USAJOBS_API_KEY", "test-key-value")
    monkeypatch.setenv("USAJOBS_USER_AGENT", "dev@opportunityos.example")

    fixture = {
        "SearchResult": {
            "SearchResultCountAll": 60,
            "SearchResultItems": [
                {
                    "MatchedObjectId": "778899",
                    "MatchedObjectDescriptor": {
                        "PositionID": "POS-77",
                        "PositionTitle": "Student Trainee (Computer Science)",
                        "OrganizationName": "NASA",
                        "PositionURI": "https://www.usajobs.gov/job/778899",
                        "ApplyURI": ["https://www.usajobs.gov/job/778899/apply"],
                        "PositionStartDate": "2027-01-01T00:00:00",
                        "PositionEndDate": "2027-02-01T23:59:59",
                        "PositionRemuneration": [
                            {
                                "MinimumRange": "45000",
                                "MaximumRange": "60000",
                                "RateIntervalCode": "Per Year",
                            }
                        ],
                        "PositionLocation": [
                            {"CityName": "Houston", "CountrySubDivisionCode": "TX"}
                        ],
                        "UserArea": {"Details": {"HiringPath": ["student"]}},
                    },
                }
            ],
        }
    }

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization-Key"] == "test-key-value"
        assert req.headers["User-Agent"] == "dev@opportunityos.example"
        assert "HiringPath=student" in str(req.url)
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=json.dumps(fixture).encode()
        )

    conn = UsaJobsConnector(cfg, transport=httpx.MockTransport(handler), resolver=_pub_resolver)
    payloads = await conn.fetch()
    assert conn.get_next_cursor() == "2"
    rec = conn.parse(payloads[0])[0]
    cand = conn.validate(conn.normalize(rec, payloads[0]))
    assert cand.external_id == "778899"
    assert cand.reward_amount_min == Decimal("45000")
    assert cand.reward_amount_max == Decimal("60000")
    assert cand.reward_interval == "Per Year"
    assert cand.city == "Houston"
    assert cand.raw_metadata["original_classification"] == "usajobs_position"


async def test_rss_atom_and_xxe_rejection():
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Pilot</title>
    <item>
      <guid>rss-1</guid>
      <title>Global Student Challenge</title>
      <link>https://example.org/challenge?utm_source=rss</link>
      <description>Open worldwide.</description>
      <pubDate>Tue, 15 Dec 2026 10:00:00 GMT</pubDate>
    </item></channel></rss>"""

    cfg = SourceConfig(
        source_id="src-rss",
        name="Pilot RSS",
        connector_key="rss_atom",
        connector_type="rss",
        base_url="https://example.org/feed.xml",
        permission_status="rss_public",
        access_policy_approved=True,
    )
    conn = RssAtomConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, headers={"content-type": "application/rss+xml"}, content=rss_xml
            )
        ),
        resolver=_pub_resolver,
    )
    payloads = await conn.fetch()
    rec = conn.parse(payloads[0])[0]
    cand = conn.validate(conn.normalize(rec, payloads[0]))
    assert cand.external_id == "rss-1"
    assert cand.canonical_url == "https://example.org/challenge"
    assert cand.deadline_at is None  # Never invent deadline from pubDate

    # 304 Not Modified returns empty list
    conn_304 = RssAtomConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(304, headers={"content-type": "application/rss+xml"})
        ),
        resolver=_pub_resolver,
    )
    assert await conn_304.fetch() == []

    # XXE / DOCTYPE rejected
    xxe_conn = RssAtomConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                content=b'<!DOCTYPE foo [<!ENTITY xxe "bad">]><rss/>',
            )
        ),
        resolver=_pub_resolver,
    )
    xxe_payloads = await xxe_conn.fetch()
    with pytest.raises(MalformedResponseError):
        xxe_conn.parse(xxe_payloads[0])


async def test_json_feed_explicit_field_mapping_and_cursor():
    doc = {
        "meta": {"next": "cursor-abc"},
        "entries": [
            {
                "uid": "jf-1",
                "name": "Open Source Fellowship",
                "link": "https://oss.example.org/fellowship",
                "prize": {"min": 1000, "max": 5000, "ccy": "USD"},
                "country": "IN",
            }
        ],
    }
    cfg = SourceConfig(
        source_id="src-jf",
        name="OSS Feed",
        connector_key="json_feed",
        connector_type="api",
        base_url="https://oss.example.org/feed.json",
        permission_status="official_api",
        access_policy_approved=True,
        options={
            "items_path": "entries",
            "next_cursor_path": "meta.next",
            "field_map": {
                "external_id": "uid",
                "title": "name",
                "url": "link",
                "reward_amount_min": "prize.min",
                "reward_amount_max": "prize.max",
                "reward_currency": "prize.ccy",
                "country_code": "country",
            },
        },
    )
    conn = JsonFeedConnector(
        cfg,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200, headers={"content-type": "application/json"}, content=json.dumps(doc).encode()
            )
        ),
        resolver=_pub_resolver,
    )
    payloads = await conn.fetch()
    assert conn.get_next_cursor() == "cursor-abc"
    rec = conn.parse(payloads[0])[0]
    cand = conn.validate(conn.normalize(rec, payloads[0]))
    assert cand.external_id == "jf-1"
    assert cand.country_code == "IN"
    assert cand.reward_amount_max == Decimal("5000")


async def test_redis_token_bucket_allows_denies_and_fails_closed():
    class FakeRedis:
        def __init__(self, result=None, error=None):
            self.result = result
            self.error = error

        async def eval(self, *_args):
            if self.error:
                raise self.error
            return self.result

    ok_limiter = RedisTokenBucketLimiter(FakeRedis(result=[1, "0"]))
    d_ok = await ok_limiter.try_acquire("s1", 10)
    assert d_ok.allowed is True

    deny_limiter = RedisTokenBucketLimiter(FakeRedis(result=[0, "6.5"]))
    d_deny = await deny_limiter.try_acquire("s1", 10)
    assert d_deny.allowed is False
    assert d_deny.retry_after_seconds == 6.5

    down_limiter = RedisTokenBucketLimiter(FakeRedis(error=ConnectionError("redis down")))
    with pytest.raises(RateLimitError):
        await down_limiter.try_acquire("s1", 10)
