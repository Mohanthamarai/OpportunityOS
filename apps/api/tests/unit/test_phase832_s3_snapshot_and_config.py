"""Phase 8.3.2.1 tests: S3/R2 atomic immutability, bounded gunzip, integrity & factory integration."""

import builtins
import gzip
import io
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from opportunityos.core.config import Settings
from opportunityos.core.ssrf import ResponseLimitError
from opportunityos.db.base import Base
from opportunityos.db.models import RawSnapshot, Source
from opportunityos.modules.connectors.base import NormalizedCandidate, RawFetchPayload
from opportunityos.modules.ingestion.normalize import sha256_bytes
from opportunityos.modules.ingestion.pipeline import stage_candidate
from opportunityos.modules.ingestion.snapshot_store import (
    LocalFileSnapshotStore,
    S3SnapshotStore,
    SnapshotIntegrityError,
    _bounded_gunzip,
    build_snapshot_store,
)


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.metadata: dict[tuple[str, str], dict[str, str]] = {}
        self.put_calls = 0
        self.last_if_none_match: str | None = None

    def head_object(self, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise FileNotFoundError(Key)
        return {
            "ContentLength": len(self.objects[(Bucket, Key)]),
            "Metadata": dict(self.metadata.get((Bucket, Key), {})),
        }

    def put_object(
        self,
        Bucket: str,
        Key: str,
        Body: bytes,
        Metadata: dict[str, str] | None = None,
        IfNoneMatch: str | None = None,
        **_kwargs,
    ) -> dict:
        self.put_calls += 1
        self.last_if_none_match = IfNoneMatch
        if IfNoneMatch == "*" and (Bucket, Key) in self.objects:
            raise FileExistsError(f"Object already exists: {Key}")
        self.objects[(Bucket, Key)] = Body
        self.metadata[(Bucket, Key)] = dict(Metadata or {})
        return {}

    def get_object(self, Bucket: str, Key: str) -> dict:
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


def test_s3_snapshot_store_atomic_create_metadata_and_integrity():
    client = _FakeS3Client()
    store = S3SnapshotStore(bucket="opp-snapshots", client=client, prefix="prod", max_bytes=1024)

    raw = b'{"title": "Global Grant"}'
    first = store.put_immutable(
        raw,
        extension="json",
        headers={"Authorization": "Bearer secret-token", "Content-Type": "application/json"},
    )
    assert first.storage_uri.startswith("s3://opp-snapshots/prod/sha256/")
    assert first.already_existed is False
    assert client.last_if_none_match == "*"
    assert first.redacted_headers.get("authorization") == "[REDACTED]"

    # Duplicate write hits IfNoneMatch='*' precondition and verifies Metadata['sha256']
    second = store.put_immutable(raw, extension="json")
    assert second.already_existed is True
    assert second.storage_uri == first.storage_uri

    # Round-trip returns exact original bytes and verifies SHA-256 against key
    assert store.get_bytes(first.storage_uri) == raw

    # Tampered existing metadata hash MUST raise SnapshotIntegrityError
    key = first.storage_uri.removeprefix("s3://opp-snapshots/")
    client.metadata[("opp-snapshots", key)] = {"sha256": "0" * 64}
    with pytest.raises(SnapshotIntegrityError):
        store.put_immutable(raw, extension="json")

    # Corrupted gzip payload MUST raise SnapshotIntegrityError
    client.objects[("opp-snapshots", key)] = b"not-valid-gzip"
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes(first.storage_uri)

    # Valid gzip with mismatched content SHA-256 MUST raise SnapshotIntegrityError
    client.objects[("opp-snapshots", key)] = gzip.compress(b'{"title": "TAMPERED"}')
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes(first.storage_uri)

    # Mismatched bucket URI or path traversal rejected
    with pytest.raises(ValueError):
        store.get_bytes("s3://other-bucket/prod/sha256/ab/cd.json.gz")
    with pytest.raises(ValueError):
        store.get_bytes("s3://opp-snapshots/../etc/passwd")

    # Payload exceeding max_bytes rejected
    with pytest.raises(ResponseLimitError):
        store.put_immutable(b"x" * 2048, extension="bin")


def test_bounded_gunzip_rejects_oversized_payload():
    compressed = gzip.compress(b"A" * 5000)
    with pytest.raises(SnapshotIntegrityError):
        _bounded_gunzip(compressed, max_bytes=1024)
    assert len(_bounded_gunzip(compressed, max_bytes=5000)) == 5000


def test_factory_selection_and_missing_boto3_fails_explicitly(monkeypatch, tmp_path):
    local_settings = Settings(
        snapshot_storage_backend="local",
        snapshot_local_dir=str(tmp_path),
    )
    assert isinstance(build_snapshot_store(local_settings), LocalFileSnapshotStore)

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name in {"boto3", "botocore.config"}:
            raise ImportError("No module named 'boto3'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    s3_settings = Settings(snapshot_storage_backend="s3", s3_bucket="opp-snapshots")
    with pytest.raises(RuntimeError, match="boto3 is required"):
        build_snapshot_store(s3_settings)


async def test_storage_failure_creates_no_raw_snapshot_db_row():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    class _FailingStore(LocalFileSnapshotStore):
        def put_immutable(self, *_args, **_kwargs):
            raise RuntimeError("Simulated S3 outage")

    async with factory() as session:
        src = Source(
            name="Fail Test Source",
            connector_type="api",
            base_url="https://example.org/api",
            permission_status="official_api",
            access_policy_approved=True,
            is_enabled=False,
        )
        session.add(src)
        await session.flush()

        raw = b'{"title": "Test"}'
        h = sha256_bytes(raw)
        payload = RawFetchPayload(
            source_id=src.id,
            source_url="https://example.org/item",
            canonical_url="https://example.org/item",
            content_type="application/json",
            raw_bytes=raw,
            content_hash=h,
            http_status=200,
            fetched_at=datetime.now(UTC),
        )
        cand = NormalizedCandidate(
            source_id=src.id,
            external_id="item-1",
            original_url=payload.source_url,
            canonical_url=payload.canonical_url,
            content_hash=h,
            connector_version="1.0.0",
            parser_version="1.0.0",
            title="Test",
        )
        with pytest.raises(RuntimeError, match="Simulated S3 outage"):
            await stage_candidate(
                session, snapshot_store=_FailingStore("/tmp"), payload=payload, candidate=cand
            )
        rows = (await session.scalars(select(RawSnapshot))).all()
        assert rows == []

    await engine.dispose()


def test_production_settings_guards():
    with pytest.raises(ValidationError):
        Settings(app_env="production", cors_origins=["*"])

    with pytest.raises(ValidationError):
        Settings(snapshot_storage_backend="s3", s3_bucket=None)

    ok = Settings(
        app_env="production",
        cors_origins=["https://opportunityos.example"],
        snapshot_storage_backend="s3",
        s3_bucket="opp-snapshots",
        allow_in_memory_rate_limiter=False,
    )
    assert ok.snapshot_storage_backend == "s3"
