"""Phase 8.5 — Deterministic Multilingual PostgreSQL 16 Search Benchmark.

Runs ONLY against an isolated disposable benchmark database (enforces that the
database name contains 'bench' or 'test'). Generates synthetic opportunities and
translations with fixed random seeds, validates a clean reviewed-translation-only
hit plus negative trust controls, captures FULL recursive EXPLAIN (ANALYZE,
BUFFERS, FORMAT JSON) plans, and benchmarks concurrent /api/v1/search traffic.

Never modifies production schema, ranking, indexes, or visibility policies.

Usage:
    DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/opportunityos_bench \
      uv run python scripts/benchmark_multilingual_search.py \
        --opportunities 50000 --translations 25000 \
        --output-dir /tmp/phase85_50k
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import random
import statistics
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.db.models import Category, Opportunity, OpportunityTranslation, User
from opportunityos.db.session import get_db_session
from opportunityos.main import create_app

LANG_FIXTURES = [
    (
        "en",
        "Global Quantum Scholarship",
        "Open international research fellowship.",
        "Annual cohort covering tuition and mentoring.",
    ),
    (
        "es",
        "Beca de Energía Solar",
        "Convocatoria global de innovación.",
        "Financiamiento para estudiantes y jóvenes investigadores.",
    ),
    (
        "fr",
        "Bourse d'Innovation Numérique",
        "Résumé du programme international.",
        "Ouverte aux étudiants en sciences et technologie.",
    ),
    (
        "ta",
        "இளைஞர் உதவித்தொகை திட்டம்",
        "மாணவர்களுக்கு திறந்த வாய்ப்பு.",
        "ஆராய்ச்சி மற்றும் தொழில்நுட்ப மேம்பாட்டு உதவி.",
    ),
    (
        "hi",
        "वैश्विक छात्रवृत्ति कार्यक्रम",
        "छात्रों के लिए खुला अवसर।",
        "विज्ञान और नवाचार के लिए पूर्ण सहयोग।",
    ),
    (
        "ar",
        "منحة دراسية عالمية",
        "مفتوحة للطلاب والباحثين.",
        "برنامج دولي للابتكار والتكنولوجيا.",
    ),
    (
        "ja",
        "国際 AI 奨学金プログラム",
        "学生向け研究フェローシップ。",
        "年間コホートとメンタリング支援。",
    ),
    (
        "zh",
        "全球人工智能奖学金",
        "面向全球学生和研究人员。",
        "提供学费资助和导师指导。",
    ),
    (
        "ko",
        "글로벌 인공지능 장학금",
        "전 세계 학생 대상 프로그램.",
        "연구 및 혁신 프로젝트 지원.",
    ),
    (
        "th",
        "ทุนการศึกษาด้านพลังงาน",
        "เปิดรับนักศึกษานานาชาติ",
        "โครงการวิจัยและพัฒนานวัตกรรม",
    ),
]
COUNTRIES = ["US", "DE", "IN", "FR", "ES", "JP", "CN", "KR", "TH", "GB"]

# New clean markers (never reusing Phase 7C.3.4's defective QuantiqueUniq fixture)
MARKER_REVIEWED_TITLE = "Phase85ReviewedTitleOnly"
MARKER_REVIEWED_SUMMARY = "Phase85ReviewedSummaryOnly"
MARKER_MULTILANG_EXACT = "Phase85MultiLangExact"
MARKER_STALE_CTRL = "Phase85StaleControl"
MARKER_UNREV_CTRL = "Phase85UnreviewedControl"
MARKER_UNPUB_CTRL = "Phase85UnpubParentControl"
TEST_REVIEWER_ID = "00000000-0000-4000-9000-00000000f001"


def _assert_disposable_db(database_url: str) -> str:
    parsed = urlparse(database_url)
    db_name = (parsed.path or "").lstrip("/")
    if not any(tok in db_name.lower() for tok in ("bench", "test")):
        raise RuntimeError(
            f"Refusing to run benchmark against non-disposable database {db_name!r}. "
            "Database name must contain 'bench' or 'test'."
        )
    return db_name


def _runner_hardware_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "cpu_count": os.cpu_count(),
        "platform": platform.platform(),
        "python": platform.python_version(),
    }
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                info["mem_total_raw"] = line.split(":", 1)[1].strip()
                break
    return info


def flatten_plan_nodes(node: dict[str, Any], depth: int = 0) -> list[dict[str, Any]]:
    """Recursively traverse a PostgreSQL JSON EXPLAIN plan node."""
    entry = {
        "depth": depth,
        "node_type": node.get("Node Type"),
        "parent_relationship": node.get("Parent Relationship"),
        "relation_name": node.get("Relation Name"),
        "alias": node.get("Alias"),
        "index_name": node.get("Index Name"),
        "index_cond": node.get("Index Cond"),
        "filter": node.get("Filter"),
        "plan_rows": node.get("Plan Rows"),
        "actual_rows": node.get("Actual Rows"),
        "actual_loops": node.get("Actual Loops"),
        "actual_total_time_ms": node.get("Actual Total Time"),
        "shared_hit_blocks": node.get("Shared Hit Blocks"),
        "shared_read_blocks": node.get("Shared Read Blocks"),
        "shared_dirtied_blocks": node.get("Shared Dirtied Blocks"),
        "temp_read_blocks": node.get("Temp Read Blocks"),
        "temp_written_blocks": node.get("Temp Written Blocks"),
    }
    out = [entry]
    for child in node.get("Plans") or []:
        out.extend(flatten_plan_nodes(child, depth + 1))
    return out


async def generate_dataset(
    session: AsyncSession,
    *,
    num_opportunities: int,
    num_translations: int,
    seed: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    rng = random.Random(seed)
    now = datetime(2027, 1, 15, tzinfo=UTC)

    # Clear disposable tables cleanly for reproducible reruns
    await session.execute(text("TRUNCATE TABLE opportunity_translations, opportunities CASCADE"))
    reviewer = await session.get(User, TEST_REVIEWER_ID)
    if reviewer is None:
        session.add(
            User(
                id=TEST_REVIEWER_ID,
                email="bench-reviewer@opportunityos.invalid",
                display_name="Benchmark Synthetic Reviewer",
                role="reviewer",
            )
        )
        await session.flush()

    cats = (await session.scalars(select(Category))).all()
    if len(cats) != 15:
        raise RuntimeError(f"Expected 15 seeded canonical categories, found {len(cats)}.")
    cat_ids = [c.id for c in cats]

    # Insert deterministic main synthetic opportunities
    batch_size = 2000
    opp_rows: list[dict[str, Any]] = []
    for i in range(num_opportunities):
        lang, base_t, base_s, base_d = LANG_FIXTURES[i % len(LANG_FIXTURES)]
        is_pub = (i % 5) != 0  # ~80% published/verified, ~20% pending/unpublished
        opp_rows.append(
            {
                "id": f"00000000-0000-4000-8000-{i:012d}",
                "category_id": cat_ids[i % len(cat_ids)],
                "canonical_slug": f"bench-opp-{i}",
                "title": f"{base_t} #{i}",
                "summary": f"{base_s} Cohort {i}.",
                "description": f"{base_d} Track {i % 7}.",
                "language_code": lang,
                "country_code": COUNTRIES[rng.randrange(len(COUNTRIES))],
                "is_global": (i % 3 == 0),
                "deadline_at": now + timedelta(days=(i % 180) + 1),
                "verification_status": "verified" if is_pub else "pending_review",
                "lifecycle_status": "open" if is_pub else "draft",
                "is_published": is_pub,
                "version": 1,
                "created_at": now,
                "updated_at": now,
            }
        )
        if len(opp_rows) >= batch_size:
            await session.execute(Opportunity.__table__.insert(), opp_rows)
            opp_rows.clear()
    if opp_rows:
        await session.execute(Opportunity.__table__.insert(), opp_rows)

    # Insert dedicated clean control opportunities (never overlapping modulo rules!)
    control_opps = [
        {
            "id": "00000000-0000-4000-9100-000000000001",
            "category_id": cat_ids[0],
            "canonical_slug": "phase85-ctrl-reviewed-title",
            "title": "European Deep Tech Fellowship",
            "summary": "Canonical English overview without target token.",
            "description": "Canonical English program details.",
            "language_code": "en",
            "country_code": "FR",
            "is_global": False,
            "deadline_at": now + timedelta(days=45),
            "verification_status": "verified",
            "lifecycle_status": "open",
            "is_published": True,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "00000000-0000-4000-9100-000000000002",
            "category_id": cat_ids[1],
            "canonical_slug": "phase85-ctrl-reviewed-summary",
            "title": "Climate Innovation Residency",
            "summary": "Standard English summary line.",
            "description": "Standard English residency description.",
            "language_code": "en",
            "country_code": "ES",
            "is_global": True,
            "deadline_at": now + timedelta(days=60),
            "verification_status": "verified",
            "lifecycle_status": "open",
            "is_published": True,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "00000000-0000-4000-9100-000000000003",
            "category_id": cat_ids[2],
            "canonical_slug": "phase85-ctrl-multilang-exact",
            "title": "Global Science Summit",
            "summary": "International exchange opportunity.",
            "description": "Annual conference for researchers.",
            "language_code": "en",
            "country_code": "FR",
            "is_global": True,
            "deadline_at": now + timedelta(days=75),
            "verification_status": "verified",
            "lifecycle_status": "open",
            "is_published": True,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "00000000-0000-4000-9100-000000000004",
            "category_id": cat_ids[3],
            "canonical_slug": "phase85-ctrl-stale",
            "title": "Renewable Energy Grant",
            "summary": "Canonical summary.",
            "description": "Canonical description.",
            "language_code": "en",
            "country_code": "DE",
            "is_global": True,
            "deadline_at": now + timedelta(days=90),
            "verification_status": "verified",
            "lifecycle_status": "open",
            "is_published": True,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "00000000-0000-4000-9100-000000000005",
            "category_id": cat_ids[4],
            "canonical_slug": "phase85-ctrl-unreviewed",
            "title": "Biotech Research Award",
            "summary": "Canonical summary.",
            "description": "Canonical description.",
            "language_code": "en",
            "country_code": "US",
            "is_global": True,
            "deadline_at": now + timedelta(days=90),
            "verification_status": "verified",
            "lifecycle_status": "open",
            "is_published": True,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "00000000-0000-4000-9100-000000000006",
            "category_id": cat_ids[5],
            "canonical_slug": "phase85-ctrl-unpublished",
            "title": "Draft Unpublished Program",
            "summary": "Canonical summary.",
            "description": "Canonical description.",
            "language_code": "en",
            "country_code": "GB",
            "is_global": False,
            "deadline_at": now + timedelta(days=90),
            "verification_status": "pending_review",
            "lifecycle_status": "draft",
            "is_published": False,
            "version": 1,
            "created_at": now,
            "updated_at": now,
        },
    ]
    await session.execute(Opportunity.__table__.insert(), control_opps)

    # Insert bulk synthetic translations (distributed across 0..num_opportunities-1, including multi-translation opps)
    tr_rows: list[dict[str, Any]] = []
    for i in range(num_translations):
        opp_idx = (i * 2) % num_opportunities
        # Ensure unique (opportunity_id, language_code) by shifting language offset on wrap
        wrap = (i * 2) // num_opportunities
        lang_idx = (i + 1 + wrap) % len(LANG_FIXTURES)
        tr_lang, tr_base_t, tr_base_s, tr_base_d = LANG_FIXTURES[lang_idx]
        if i % 4 == 0:
            tr_source = "human"
        elif i % 4 == 1:
            tr_source = "ai_reviewed"
        elif i % 4 == 2:
            tr_source = "official"
        else:
            tr_source = "ai_unreviewed"
        is_stale = i % 10 == 0
        reviewed_by = TEST_REVIEWER_ID if tr_source in {"human", "ai_reviewed"} else None
        reviewed_at = now if reviewed_by else None
        tr_rows.append(
            {
                "id": f"10000000-0000-4000-8000-{i:012d}",
                "opportunity_id": f"00000000-0000-4000-8000-{opp_idx:012d}",
                "language_code": tr_lang,
                "title": f"{tr_base_t} TR {i}",
                "summary": f"{tr_base_s} TR {i}.",
                "description": f"{tr_base_d} TR {i}.",
                "translation_source": tr_source,
                "is_stale": is_stale,
                "provider": "synthetic-bench" if tr_source.startswith("ai_") else None,
                "model": "bench-v1" if tr_source.startswith("ai_") else None,
                "reviewed_by_user_id": reviewed_by,
                "reviewed_at": reviewed_at,
                "created_at": now,
                "updated_at": now,
            }
        )
        if len(tr_rows) >= batch_size:
            await session.execute(OpportunityTranslation.__table__.insert(), tr_rows)
            tr_rows.clear()
    if tr_rows:
        await session.execute(OpportunityTranslation.__table__.insert(), tr_rows)

    # Insert deterministic control translations
    control_trs = [
        {
            "id": "10000000-0000-4000-9100-000000000001",
            "opportunity_id": "00000000-0000-4000-9100-000000000001",
            "language_code": "fr-FR",
            "title": f"Programme Européen {MARKER_REVIEWED_TITLE}",
            "summary": "Résumé vérifié en français.",
            "description": "Description vérifiée.",
            "translation_source": "ai_reviewed",
            "is_stale": False,
            "provider": "synthetic-bench",
            "model": "bench-v1",
            "reviewed_by_user_id": TEST_REVIEWER_ID,
            "reviewed_at": now,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "10000000-0000-4000-9100-000000000002",
            "opportunity_id": "00000000-0000-4000-9100-000000000002",
            "language_code": "es",
            "title": "Residencia de Innovación Climática",
            "summary": f"Resumen verificado con marcador {MARKER_REVIEWED_SUMMARY}.",
            "description": "Descripción verificada.",
            "translation_source": "human",
            "is_stale": False,
            "reviewed_by_user_id": TEST_REVIEWER_ID,
            "reviewed_at": now,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "10000000-0000-4000-9100-000000000003",
            "opportunity_id": "00000000-0000-4000-9100-000000000003",
            "language_code": "fr",
            "title": f"Sommet Mondial Base FR {MARKER_MULTILANG_EXACT}",
            "summary": "Version française de base.",
            "description": "Détails de base.",
            "translation_source": "human",
            "is_stale": False,
            "reviewed_by_user_id": TEST_REVIEWER_ID,
            "reviewed_at": now,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "10000000-0000-4000-9100-000000000004",
            "opportunity_id": "00000000-0000-4000-9100-000000000003",
            "language_code": "fr-FR",
            "title": f"Sommet Mondial Exact FR-FR {MARKER_MULTILANG_EXACT}",
            "summary": "Version française régionale exacte.",
            "description": "Détails régionaux.",
            "translation_source": "official",
            "is_stale": False,
            "created_at": now,
            "updated_at": now,
        },
        # Negative controls — MUST NEVER appear in public search
        {
            "id": "10000000-0000-4000-9100-000000000005",
            "opportunity_id": "00000000-0000-4000-9100-000000000004",
            "language_code": "de",
            "title": f"Veraltet {MARKER_STALE_CTRL}",
            "summary": "Stale translation control.",
            "description": "Must be excluded.",
            "translation_source": "human",
            "is_stale": True,
            "reviewed_by_user_id": TEST_REVIEWER_ID,
            "reviewed_at": now,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "10000000-0000-4000-9100-000000000006",
            "opportunity_id": "00000000-0000-4000-9100-000000000005",
            "language_code": "es",
            "title": f"No revisado {MARKER_UNREV_CTRL}",
            "summary": "AI unreviewed control.",
            "description": "Must be excluded.",
            "translation_source": "ai_unreviewed",
            "is_stale": False,
            "provider": "synthetic-bench",
            "model": "bench-v1",
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "10000000-0000-4000-9100-000000000007",
            "opportunity_id": "00000000-0000-4000-9100-000000000006",
            "language_code": "fr",
            "title": f"Parent non publié {MARKER_UNPUB_CTRL}",
            "summary": "Unpublished parent control.",
            "description": "Must be excluded.",
            "translation_source": "official",
            "is_stale": False,
            "created_at": now,
            "updated_at": now,
        },
    ]
    tr_defaults = {
        "provider": None,
        "model": None,
        "reviewed_by_user_id": None,
        "reviewed_at": None,
    }
    normalized_control_trs = [{**tr_defaults, **row} for row in control_trs]
    await session.execute(OpportunityTranslation.__table__.insert(), normalized_control_trs)
    await session.commit()

    await session.execute(text("ANALYZE opportunities"))
    await session.execute(text("ANALYZE opportunity_translations"))

    actual_opps = await session.scalar(text("SELECT count(*) FROM opportunities"))
    actual_trs = await session.scalar(text("SELECT count(*) FROM opportunity_translations"))
    db_size = await session.scalar(
        text("SELECT pg_size_pretty(pg_database_size(current_database()))")
    )
    idx_rows = (
        (
            await session.execute(
                text(
                    """
                SELECT indexname, tablename, pg_size_pretty(pg_relation_size(indexname::regclass)) AS size
                FROM pg_indexes
                WHERE tablename IN ('opportunities', 'opportunity_translations')
                ORDER BY tablename, indexname
                """
                )
            )
        )
        .mappings()
        .all()
    )

    return {
        "seed": seed,
        "generation_seconds": round(time.perf_counter() - t0, 2),
        "opportunities": int(actual_opps or 0),
        "translations": int(actual_trs or 0),
        "database_size": db_size,
        "indexes": [dict(r) for r in idx_rows],
    }


def _pct(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = max(0, math.ceil(pct * len(sorted_vals)) - 1)
    return round(sorted_vals[idx], 2)


async def run_benchmark(args: argparse.Namespace) -> None:
    database_url = os.environ.get("DATABASE_URL", "")
    db_name = _assert_disposable_db(database_url)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    plans_dir = output_dir / "plans"
    plans_dir.mkdir(parents=True, exist_ok=True)

    engine = create_async_engine(database_url, pool_size=30, max_overflow=30)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as seed_session:
        dataset_stats = await generate_dataset(
            seed_session,
            num_opportunities=args.opportunities,
            num_translations=args.translations,
            seed=args.seed,
        )

    app = create_app()

    async def override_db():
        async with factory() as req_session:
            yield req_session

    app.dependency_overrides[get_db_session] = override_db

    trust_checks: dict[str, Any] = {}
    latencies: dict[str, Any] = {}
    plans_summary: dict[str, Any] = {}
    concurrency_results: list[dict[str, Any]] = []

    bench_queries: list[tuple[str, dict[str, str]]] = [
        ("en_title_fts", {"q": "Quantum"}),
        ("en_summary_fts", {"q": "international"}),
        ("es_unaccent_fts", {"q": "Energia"}),
        ("fr_unaccent_fts", {"q": "Resume"}),
        ("ta_unicode", {"q": "உதவித்தொகை"}),
        ("hi_unicode", {"q": "छात्रवृत्ति"}),
        ("ar_unicode", {"q": "منحة"}),
        ("ja_substring", {"q": "奨学金"}),
        ("zh_substring", {"q": "奖学金"}),
        ("ko_substring", {"q": "장학금"}),
        ("th_substring", {"q": "ทุนการศึกษา"}),
        ("tr_only_reviewed_title", {"q": MARKER_REVIEWED_TITLE}),
        ("tr_only_reviewed_summary", {"q": MARKER_REVIEWED_SUMMARY}),
        ("exact_bcp47_fr_fr", {"q": MARKER_MULTILANG_EXACT, "lang": "fr-FR"}),
        ("base_lang_fallback_fr_ca", {"q": MARKER_MULTILANG_EXACT, "lang": "fr-CA"}),
        ("short_2char_latin", {"q": "AI"}),
        ("short_2char_cjk", {"q": "奨学"}),
        ("no_result", {"q": "zzzznonexistenttoken999"}),
    ]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://bench") as client:
        # 1. Strict correctness & trust checks (fail fast if broken!)
        r_title = (await client.get("/api/v1/search", params={"q": MARKER_REVIEWED_TITLE})).json()
        r_sum = (await client.get("/api/v1/search", params={"q": MARKER_REVIEWED_SUMMARY})).json()
        r_exact = (
            await client.get(
                "/api/v1/search", params={"q": MARKER_MULTILANG_EXACT, "lang": "fr-FR"}
            )
        ).json()
        r_fb = (
            await client.get(
                "/api/v1/search", params={"q": MARKER_MULTILANG_EXACT, "lang": "fr-CA"}
            )
        ).json()
        r_stale = (await client.get("/api/v1/search", params={"q": MARKER_STALE_CTRL})).json()
        r_unrev = (await client.get("/api/v1/search", params={"q": MARKER_UNREV_CTRL})).json()
        r_unpub = (await client.get("/api/v1/search", params={"q": MARKER_UNPUB_CTRL})).json()

        trust_checks = {
            "reviewed_title_only_total_eq_1": r_title["total"] == 1,
            "reviewed_title_only_overlay_lang": (
                r_title["items"][0]["matched_translation_language"] if r_title["items"] else None
            ),
            "reviewed_title_only_marker_absent_in_canonical": bool(
                r_title["items"]
                and MARKER_REVIEWED_TITLE not in (r_title["items"][0]["title"] or "")
                and MARKER_REVIEWED_TITLE not in (r_title["items"][0]["summary"] or "")
            ),
            "reviewed_title_only_overlay_has_marker": bool(
                r_title["items"]
                and MARKER_REVIEWED_TITLE
                in (r_title["items"][0]["matched_translation_title"] or "")
            ),
            "reviewed_summary_only_total_eq_1": r_sum["total"] == 1,
            "reviewed_summary_only_overlay_has_marker": bool(
                r_sum["items"]
                and MARKER_REVIEWED_SUMMARY
                in (r_sum["items"][0]["matched_translation_summary"] or "")
            ),
            "multilang_exact_fr_fr_total_eq_1_no_dups": (
                r_exact["total"] == 1
                and len(r_exact["items"]) == 1
                and r_exact["items"][0]["matched_translation_language"] == "fr-FR"
            ),
            "multilang_fallback_fr_ca_uses_fr": (
                r_fb["total"] == 1
                and len(r_fb["items"]) == 1
                and r_fb["items"][0]["matched_translation_language"] == "fr"
            ),
            "stale_control_excluded": r_stale["total"] == 0,
            "ai_unreviewed_control_excluded": r_unrev["total"] == 0,
            "unpublished_parent_control_excluded": r_unpub["total"] == 0,
        }

        # 2. Single-client API latency benchmark (warm-up + 20 measured calls)
        for name, params in bench_queries:
            for _ in range(args.warmup):
                await client.get("/api/v1/search", params=params)
            times_ms: list[float] = []
            last_status = 0
            last_total = 0
            dup_count = 0
            matched_lang = None
            for _ in range(20):
                t0 = time.perf_counter()
                resp = await client.get("/api/v1/search", params=params)
                times_ms.append((time.perf_counter() - t0) * 1000.0)
                last_status = resp.status_code
                if resp.status_code == 200:
                    payload = resp.json()
                    last_total = payload["total"]
                    ids = [it["id"] for it in payload["items"]]
                    dup_count += len(ids) - len(set(ids))
                    if payload["items"]:
                        matched_lang = payload["items"][0].get("matched_translation_language")
            times_ms.sort()
            latencies[name] = {
                "query": params,
                "status": last_status,
                "total": last_total,
                "duplicates": dup_count,
                "sample_matched_lang": matched_lang,
                "p50_ms": round(statistics.median(times_ms), 2),
                "p95_ms": _pct(times_ms, 0.95),
                "max_ms": round(times_ms[-1], 2),
            }
            print(
                f"QUERY {name}: total={last_total} p50={latencies[name]['p50_ms']}ms p95={latencies[name]['p95_ms']}ms",
                flush=True,
            )

        # 3. Concurrent API load test across 1, 5, 10, 25, 50
        conc_levels = [int(x.strip()) for x in args.concurrency.split(",") if x.strip()]
        mixed_pool = [
            {"q": "Quantum"},
            {"q": "Energia"},
            {"q": "奨学金"},
            {"q": MARKER_REVIEWED_TITLE},
            {"q": "छात्रवृत्ति"},
            {"q": MARKER_MULTILANG_EXACT, "lang": "fr-FR"},
        ]
        for level in conc_levels:
            total_reqs = max(level, args.requests_per_level)
            sem = asyncio.Semaphore(level)
            statuses: dict[str, int] = {}
            req_times: list[float] = []
            timeouts = 0
            correctness_failures = 0

            async def one_call(
                idx: int,
                _sem: asyncio.Semaphore = sem,
                _req_times: list[float] = req_times,
                _statuses: dict[str, int] = statuses,
            ) -> None:
                nonlocal timeouts, correctness_failures
                params = mixed_pool[idx % len(mixed_pool)]
                async with _sem:
                    t0 = time.perf_counter()
                    try:
                        resp = await client.get("/api/v1/search", params=params, timeout=15.0)
                        elapsed = (time.perf_counter() - t0) * 1000.0
                        _req_times.append(elapsed)
                        key = str(resp.status_code)
                        _statuses[key] = _statuses.get(key, 0) + 1
                        if resp.status_code == 200:
                            body = resp.json()
                            ids = [it["id"] for it in body["items"]]
                            if len(ids) != len(set(ids)):
                                correctness_failures += 1
                            if params["q"] == MARKER_REVIEWED_TITLE and body["total"] != 1:
                                correctness_failures += 1
                    except TimeoutError:
                        timeouts += 1
                        _statuses["timeout"] = _statuses.get("timeout", 0) + 1
                    except Exception:
                        _statuses["error"] = _statuses.get("error", 0) + 1

            wall_t0 = time.perf_counter()
            await asyncio.gather(*(one_call(i) for i in range(total_reqs)))
            wall_s = time.perf_counter() - wall_t0
            req_times.sort()
            ok_count = statuses.get("200", 0)
            concurrency_results.append(
                {
                    "concurrency": level,
                    "attempted": total_reqs,
                    "succeeded": ok_count,
                    "failed": total_reqs - ok_count,
                    "statuses": statuses,
                    "throughput_rps": round(total_reqs / wall_s, 2) if wall_s > 0 else 0.0,
                    "p50_ms": round(statistics.median(req_times), 2) if req_times else 0.0,
                    "p95_ms": _pct(req_times, 0.95),
                    "max_ms": round(req_times[-1], 2) if req_times else 0.0,
                    "timeouts": timeouts,
                    "correctness_failures": correctness_failures,
                }
            )

    # 4. Full recursive EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) + DB-only latency
    explain_sqls = {
        "fts_quantum": (
            "SELECT id, title FROM opportunities "
            "WHERE is_published = TRUE AND verification_status = 'verified' "
            "AND search_vector @@ websearch_to_tsquery('simple', unaccent('Quantum')) LIMIT 20"
        ),
        "fts_unaccent_es": (
            "SELECT id, title FROM opportunities "
            "WHERE is_published = TRUE AND verification_status = 'verified' "
            "AND search_vector @@ websearch_to_tsquery('simple', unaccent('Energia')) LIMIT 20"
        ),
        "fts_tr_exists_reviewed_title": (
            "SELECT o.id FROM opportunities o "
            "WHERE o.is_published = TRUE AND o.verification_status = 'verified' "
            "AND (o.search_vector @@ websearch_to_tsquery('simple', unaccent('Phase85ReviewedTitleOnly')) "
            "OR EXISTS (SELECT 1 FROM opportunity_translations t "
            "WHERE t.opportunity_id = o.id AND t.is_stale = FALSE "
            "AND t.translation_source IN ('official','human','ai_reviewed') "
            "AND t.search_vector @@ websearch_to_tsquery('simple', unaccent('Phase85ReviewedTitleOnly')))) LIMIT 20"
        ),
        "fts_union_reviewed_title": (
            "SELECT o.id FROM opportunities o "
            "JOIN ("
            "  SELECT id AS opp_id FROM opportunities "
            "  WHERE is_published = TRUE AND verification_status = 'verified' "
            "  AND search_vector @@ websearch_to_tsquery('simple', unaccent('Phase85ReviewedTitleOnly')) "
            "  UNION "
            "  SELECT opportunity_id AS opp_id FROM opportunity_translations "
            "  WHERE is_stale = FALSE "
            "  AND translation_source IN ('official','human','ai_reviewed') "
            "  AND search_vector @@ websearch_to_tsquery('simple', unaccent('Phase85ReviewedTitleOnly'))"
            ") m ON m.opp_id = o.id "
            "WHERE o.is_published = TRUE AND o.verification_status = 'verified' LIMIT 20"
        ),
        "cjk_ilike_ja_3char": (
            "SELECT id, title FROM opportunities "
            "WHERE is_published = TRUE AND verification_status = 'verified' "
            "AND (title ILIKE '%奨学金%' OR summary ILIKE '%奨学金%' OR description ILIKE '%奨学金%') LIMIT 20"
        ),
        "cjk_ilike_ja_2char": (
            "SELECT id, title FROM opportunities "
            "WHERE is_published = TRUE AND verification_status = 'verified' "
            "AND (title ILIKE '%奨学%' OR summary ILIKE '%奨学%' OR description ILIKE '%奨学%') LIMIT 20"
        ),
        "cjk_tr_exists_ja_3char": (
            "SELECT o.id FROM opportunities o "
            "WHERE o.is_published = TRUE AND o.verification_status = 'verified' "
            "AND EXISTS (SELECT 1 FROM opportunity_translations t "
            "WHERE t.opportunity_id = o.id AND t.is_stale = FALSE "
            "AND t.translation_source IN ('official','human','ai_reviewed') "
            "AND (t.title ILIKE '%奨学金%' OR t.summary ILIKE '%奨学金%')) LIMIT 20"
        ),
    }
    async with factory() as exp_session:
        for key, sql in explain_sqls.items():
            raw = await exp_session.scalar(text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"))
            plan_list = raw if isinstance(raw, list) else json.loads(raw)
            plan_obj = plan_list[0]
            (plans_dir / f"explain_{key}.json").write_text(
                json.dumps(plan_list, indent=2), encoding="utf-8"
            )
            nested_nodes = flatten_plan_nodes(plan_obj["Plan"])
            plans_summary[key] = {
                "planning_time_ms": plan_obj.get("Planning Time"),
                "execution_time_ms": plan_obj.get("Execution Time"),
                "nodes": nested_nodes,
            }

    await engine.dispose()

    report = {
        "database_name": db_name,
        "hardware": _runner_hardware_info(),
        "dataset": dataset_stats,
        "trust_checks": trust_checks,
        "single_client_api_latencies": latencies,
        "concurrency_results": concurrency_results,
        "explain_plans_summary": plans_summary,
    }
    (output_dir / "benchmark_results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Also write concise Markdown summary
    lines = [
        f"# Phase 8.5 Benchmark Summary ({dataset_stats['opportunities']:,} opps / {dataset_stats['translations']:,} translations)",
        "",
        f"- **Seed:** `{dataset_stats['seed']}` | **Gen time:** `{dataset_stats['generation_seconds']}s` | **DB size:** `{dataset_stats['database_size']}`",
        f"- **Hardware:** `{report['hardware']}`",
        "",
        "## Trust & Correctness Checks",
        *[f"- `{k}`: `{v}`" for k, v in trust_checks.items()],
        "",
        "## Single-Client API Latencies (ms)",
        "| Query | Total | Dups | Lang | p50 | p95 | max |",
        "|---|---:|---:|---|---:|---:|---:|",
        *[
            f"| `{k}` | {v['total']} | {v['duplicates']} | {v['sample_matched_lang'] or '-'} | {v['p50_ms']} | {v['p95_ms']} | {v['max_ms']} |"
            for k, v in latencies.items()
        ],
        "",
        "## Concurrent API Load Test",
        "| Concurrency | Attempted | OK | Failed | RPS | p50 ms | p95 ms | max ms | Timeouts | Correctness Fails |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        *[
            f"| {r['concurrency']} | {r['attempted']} | {r['succeeded']} | {r['failed']} | {r['throughput_rps']} | {r['p50_ms']} | {r['p95_ms']} | {r['max_ms']} | {r['timeouts']} | {r['correctness_failures']} |"
            for r in concurrency_results
        ],
    ]
    (output_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"BENCH_SUMMARY_WRITTEN dir={output_dir}")
    print(json.dumps({"trust_checks": trust_checks, "dataset": dataset_stats}, indent=2))
    all_ok = all(v is True or (isinstance(v, str) and v) for v in trust_checks.values())
    if not all_ok:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--opportunities", type=int, default=50000)
    parser.add_argument("--translations", type=int, default=25000)
    parser.add_argument("--seed", type=int, default=8502026)
    parser.add_argument("--concurrency", type=str, default="1,5,10,25,50")
    parser.add_argument("--requests-per-level", type=int, default=60)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--output-dir", type=str, default="/tmp/phase85_bench")
    args = parser.parse_args()
    asyncio.run(run_benchmark(args))


if __name__ == "__main__":
    main()
