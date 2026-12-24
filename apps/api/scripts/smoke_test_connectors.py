"""Opt-in live smoke test for official OpportunityOS source connectors.

NEVER run in normal CI. Requires explicit flag `--confirm-live` (or RUN_LIVE_SMOKE_TESTS=1).
Does NOT write to the database and NEVER publishes opportunities.

Usage (from apps/api):
  uv run python scripts/smoke_test_connectors.py --confirm-live --source grants_gov
  uv run python scripts/smoke_test_connectors.py --confirm-live --source eu_sedia
  uv run python scripts/smoke_test_connectors.py --confirm-live --source usajobs
"""

import argparse
import asyncio
import os
import sys

from opportunityos.modules.connectors.base import SourceConfig
from opportunityos.modules.connectors.eu_funding_tenders_api import (
    EU_SEDIA_SEARCH_URL,
    EuFundingTendersConnector,
)
from opportunityos.modules.connectors.grants_gov_api import (
    GRANTS_SEARCH_URL,
    GrantsGovConnector,
)
from opportunityos.modules.connectors.usajobs_api import (
    USAJOBS_SEARCH_URL,
    UsaJobsConnector,
)


async def _run_source(name: str) -> None:
    if name == "grants_gov":
        cfg = SourceConfig(
            source_id="smoke-grants",
            name="Grants.gov Smoke",
            connector_key="grants_gov_api",
            connector_type="api",
            base_url=GRANTS_SEARCH_URL,
            permission_status="official_api",
            access_policy_approved=True,
            options={"rows": 2},
        )
        conn = GrantsGovConnector(cfg)
    elif name == "eu_sedia":
        cfg = SourceConfig(
            source_id="smoke-eu",
            name="EU SEDIA Smoke",
            connector_key="eu_funding_tenders_api",
            connector_type="api",
            base_url=EU_SEDIA_SEARCH_URL,
            permission_status="official_api",
            access_policy_approved=True,
            options={"page_size": 2},
        )
        conn = EuFundingTendersConnector(cfg)
    elif name == "usajobs":
        if not os.environ.get("USAJOBS_API_KEY") or not os.environ.get("USAJOBS_USER_AGENT"):
            print("[SKIP] usajobs: set USAJOBS_API_KEY and USAJOBS_USER_AGENT first.")
            return
        cfg = SourceConfig(
            source_id="smoke-usajobs",
            name="USAJOBS Smoke",
            connector_key="usajobs_api",
            connector_type="api",
            base_url=USAJOBS_SEARCH_URL,
            permission_status="official_api",
            access_policy_approved=True,
            auth_method="api_key_header",
            auth_env_key="USAJOBS_API_KEY",
            options={"results_per_page": 2},
        )
        conn = UsaJobsConnector(cfg)
    else:
        raise ValueError(f"Unknown smoke test source: {name}")

    payloads = await conn.fetch()
    records = conn.parse(payloads[0])
    print(f"[LIVE SMOKE] {name}: fetched {len(records)} records (not stored or published).")
    for rec in records[:2]:
        cand = conn.validate(conn.normalize(rec, payloads[0]))
        print(f"  - [{cand.external_id}] {cand.title} | deadline={cand.deadline_at}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument(
        "--source",
        choices=["grants_gov", "eu_sedia", "usajobs"],
        required=True,
    )
    args = parser.parse_args()

    if not args.confirm_live and os.environ.get("RUN_LIVE_SMOKE_TESTS") != "1":
        print("Refusing to hit live APIs without --confirm-live or RUN_LIVE_SMOKE_TESTS=1.")
        return 2

    asyncio.run(_run_source(args.source))
    return 0


if __name__ == "__main__":
    sys.exit(main())
