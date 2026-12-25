"""Phase 8.3.2.2 tests: bounded reads, strict content-address & gzip integrity,
AWS/R2 conditional-write handling, response-body cleanup & concurrent writes."""

import builtins
import gzip
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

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
    _parse_and_validate_content_address,
    build_snapshot_store,
)


class _ClientError(Exception):
    def __init__(self, code: str, status: int, message: str = "") -> None:
        super().__init__(message or code)
        self.response = {
            "Error": {"Code": code, "Message": message or code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class _TrackingBody:
    def __init__(self, data: bytes) -> None:
        self._buf = io.BytesIO(data)
        self.closed = False

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def close(self) -> None:
        self.closed = True


class _FakeS3Client:
    def __init__(self) -> None:
        self._lock = Lock()
        self.objects: dict[tuple[str, str], bytes] = {}
        self.metadata: dict[tuple[str, str], dict[str, str]] = {}
        self.content_lengths: dict[tuple[str, str], int | None] = {}
        self.put_calls = 0
        self.last_if_none_match: str | None = None
        self.fail_put_queue: list[Exception] = []
        self.last_body: _TrackingBody | None = None

    def head_object(self, Bucket: str, Key: str) -> dict:
        with self._lock:
            if (Bucket, Key) not in self.objects:
                raise _ClientError("NoSuchKey", 404)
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
        with self._lock:
            self.put_calls += 1
            self.last_if_none_match = IfNoneMatch
            if self.fail_put_queue:
                raise self.fail_put_queue.pop(0)
            if IfNoneMatch == "*" and (Bucket, Key) in self.objects:
                raise _ClientError("PreconditionFailed", 412, "At least one precondition failed")
            self.objects[(Bucket, Key)] = Body
            self.metadata[(Bucket, Key)] = dict(Metadata or {})
            return {}

    def get_object(self, Bucket: str, Key: str) -> dict:
        with self._lock:
            data = self.objects[(Bucket, Key)]
            override_len = self.content_lengths.get((Bucket, Key), len(data))
        body = _TrackingBody(data)
        self.last_body = body
        resp: dict = {"Body": body}
        if override_len is not None:
            resp["ContentLength"] = override_len
        return resp


def test_strict_content_address_validation():
    good_hash = "a" * 64
    digest, ext = _parse_and_validate_content_address(f"sha256/aa/{good_hash}.json.gz")
    assert digest == good_hash
    assert ext == "json"

    bad_keys = [
        "",
        "sha256/aa/short.json.gz",
        f"sha256/bb/{good_hash}.json.gz",  # wrong shard prefix
        f"sha256/aa/{'Z' * 64}.json.gz",  # invalid uppercase/non-hex
        f"sha256/aa/{'a' * 63}.json.gz",  # wrong length
        f"sha256/aa/{good_hash}.json",  # missing .gz
        f"other/aa/{good_hash}.json.gz",  # wrong top prefix
        f"sha256/aa/../{good_hash}.json.gz",  # path traversal
        f"/sha256/aa/{good_hash}.json.gz",  # leading slash
        f"sha256\\aa\\{good_hash}.json.gz",  # backslash
    ]
    for bad in bad_keys:
        with pytest.raises(SnapshotIntegrityError):
            _parse_and_validate_content_address(bad)


def test_strict_gzip_validation():
    valid = gzip.compress(b"hello opportunityos")
    assert _bounded_gunzip(valid, max_bytes=1024) == b"hello opportunityos"

    # Empty payload
    with pytest.raises(SnapshotIntegrityError):
        _bounded_gunzip(b"", max_bytes=1024)

    # Oversized decompressed content
    big = gzip.compress(b"A" * 5000)
    with pytest.raises(SnapshotIntegrityError):
        _bounded_gunzip(big, max_bytes=1024)
    assert len(_bounded_gunzip(big, max_bytes=5000)) == 5000

    # Truncated gzip stream
    with pytest.raises(SnapshotIntegrityError, match="Truncated"):
        _bounded_gunzip(valid[:-4], max_bytes=1024)

    # Corrupt CRC32 checksum (flip a byte inside the trailer CRC)
    bad_crc = bytearray(valid)
    bad_crc[-5] ^= 0xFF
    with pytest.raises(SnapshotIntegrityError):
        _bounded_gunzip(bytes(bad_crc), max_bytes=1024)

    # Unexpected trailing bytes
    with pytest.raises(SnapshotIntegrityError, match="trailing"):
        _bounded_gunzip(valid + b"extra", max_bytes=1024)

    # Concatenated gzip members rejected
    with pytest.raises(SnapshotIntegrityError, match="trailing|concatenated"):
        _bounded_gunzip(valid + valid, max_bytes=1024)


def test_local_store_bounded_reads_and_integrity(tmp_path: Path):
    store = LocalFileSnapshotStore(tmp_path, max_bytes=1024, max_compressed_bytes=256)
    raw = b'{"title": "Local Grant"}'
    stored = store.put_immutable(raw, extension="json")
    assert store.get_bytes(stored.storage_uri) == raw

    # Malformed URI / traversal rejected
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes("file://not/a/valid/key.json.gz")
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes("file://sha256/aa/../etc/passwd")

    # Oversized compressed local object rejected before reading
    rel = stored.storage_uri.removeprefix("file://")
    target = tmp_path / rel
    target.write_bytes(b"X" * 300)
    with pytest.raises(SnapshotIntegrityError, match="exceeds limit"):
        store.get_bytes(stored.storage_uri)

    # Content hash mismatch rejected
    target.write_bytes(gzip.compress(b'{"title": "TAMPERED"}'))
    with pytest.raises(SnapshotIntegrityError, match="SHA-256 mismatch"):
        store.get_bytes(stored.storage_uri)


def test_local_store_existing_object_verification_and_race(tmp_path: Path, monkeypatch):
    store = LocalFileSnapshotStore(tmp_path, max_bytes=1024, max_compressed_bytes=512)
    raw = b'{"title": "Verified Local Snapshot"}'

    first = store.put_immutable(raw, extension="json")
    assert first.already_existed is False

    # Existing valid object reuse succeeds with already_existed=True
    reused = store.put_immutable(raw, extension="json")
    assert reused.already_existed is True
    assert reused.storage_uri == first.storage_uri

    rel = first.storage_uri.removeprefix("file://")
    target = tmp_path / rel

    # Existing object with corrupted gzip MUST raise SnapshotIntegrityError
    target.write_bytes(b"corrupt-not-gzip")
    with pytest.raises(SnapshotIntegrityError):
        store.put_immutable(raw, extension="json")

    # Existing object with wrong content hash MUST raise SnapshotIntegrityError
    target.write_bytes(gzip.compress(b'{"title": "TAMPERED"}'))
    with pytest.raises(SnapshotIntegrityError, match="SHA-256 mismatch"):
        store.put_immutable(raw, extension="json")

    # Restore valid content and simulate FileExistsError race where exists() returned False
    target.write_bytes(gzip.compress(raw))
    real_exists = Path.exists

    def fake_exists(self: Path) -> bool:
        if self == target:
            return False
        return real_exists(self)

    monkeypatch.setattr(Path, "exists", fake_exists)
    raced_ok = store.put_immutable(raw, extension="json")
    assert raced_ok.already_existed is True
    assert raced_ok.storage_uri == first.storage_uri

    # Simulate FileExistsError race where winning file is corrupt -> MUST raise
    target.write_bytes(gzip.compress(b'{"title": "BAD_RACE"}'))
    with pytest.raises(SnapshotIntegrityError, match="SHA-256 mismatch"):
        store.put_immutable(raw, extension="json")

    # Verify no leftover temporary files remain after races/errors
    leftover_tmps = list(tmp_path.rglob("*.tmp"))
    assert leftover_tmps == []


def test_local_store_concurrent_writers_never_observe_empty_file(tmp_path: Path):
    """Regression test for Phase 8.3.2.2.2 CI failure (run 51808855979):
    concurrent writers must never expose a 0-byte or partial file during creation."""
    store = LocalFileSnapshotStore(tmp_path, max_bytes=4096)
    for i in range(10):
        raw = (f'{{"batch": {i}, "payload": "' + "x" * 2048 + '"}').encode()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(
                    lambda _, payload=raw: store.put_immutable(payload, extension="json"),
                    range(8),
                )
            )
        assert sum(1 for r in results if not r.already_existed) == 1
        assert store.get_bytes(results[0].storage_uri) == raw
    assert list(tmp_path.rglob("*.tmp")) == []


def test_s3_store_conditional_writes_bounded_reads_and_cleanup():
    client = _FakeS3Client()
    store = S3SnapshotStore(
        bucket="opp-snapshots",
        client=client,
        prefix="prod",
        max_bytes=1024,
        max_compressed_bytes=256,
    )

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

    # Round-trip closes response body
    assert store.get_bytes(first.storage_uri) == raw
    assert client.last_body is not None and client.last_body.closed is True

    # 412 PreconditionFailed verifies metadata AND actual content
    second = store.put_immutable(raw, extension="json")
    assert second.already_existed is True
    assert second.storage_uri == first.storage_uri

    # 412 with tampered metadata hash MUST fail
    key = first.storage_uri.removeprefix("s3://opp-snapshots/")
    client.metadata[("opp-snapshots", key)] = {"sha256": "0" * 64}
    with pytest.raises(SnapshotIntegrityError, match="metadata SHA-256 mismatch"):
        store.put_immutable(raw, extension="json")

    # 412 with matching metadata BUT tampered object content MUST fail
    client.metadata[("opp-snapshots", key)] = {"sha256": first.content_hash}
    original_gz = client.objects[("opp-snapshots", key)]
    client.objects[("opp-snapshots", key)] = gzip.compress(b'{"title": "TAMPERED"}')
    with pytest.raises(SnapshotIntegrityError, match="SHA-256 mismatch"):
        store.put_immutable(raw, extension="json")
    client.objects[("opp-snapshots", key)] = original_gz

    # Oversized S3 object rejected via ContentLength AND closes body
    client.objects[("opp-snapshots", key)] = b"Z" * 300
    client.content_lengths[("opp-snapshots", key)] = 300
    with pytest.raises(SnapshotIntegrityError, match="exceeds limit"):
        store.get_bytes(first.storage_uri)
    assert client.last_body is not None and client.last_body.closed is True

    # Oversized S3 object rejected even when ContentLength is omitted/lies
    client.content_lengths[("opp-snapshots", key)] = None
    with pytest.raises(SnapshotIntegrityError, match="exceeds limit"):
        store.get_bytes(first.storage_uri)
    assert client.last_body is not None and client.last_body.closed is True

    # Truncated S3 body (declared length > actual bytes) rejected
    client.objects[("opp-snapshots", key)] = original_gz
    client.content_lengths[("opp-snapshots", key)] = len(original_gz) + 10
    with pytest.raises(SnapshotIntegrityError, match="Truncated or mismatched"):
        store.get_bytes(first.storage_uri)
    assert client.last_body is not None and client.last_body.closed is True

    # Mismatched bucket, wrong prefix, or malformed key rejected
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes("s3://other-bucket/prod/sha256/aa/" + "a" * 64 + ".json.gz")
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes("s3://opp-snapshots/staging/sha256/aa/" + "a" * 64 + ".json.gz")
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes("s3://opp-snapshots/prod/sha256/aa/not-a-hash.json.gz")
    with pytest.raises(SnapshotIntegrityError):
        store.get_bytes("s3://opp-snapshots/../etc/passwd")

    # Payload exceeding max_bytes rejected
    with pytest.raises(ResponseLimitError):
        store.put_immutable(b"x" * 2048, extension="bin")


def test_s3_aws_409_conditional_conflict_and_non_conflict_errors():
    client = _FakeS3Client()
    store = S3SnapshotStore(bucket="opp-snapshots", client=client, max_bytes=1024)

    # AWS 409 ConditionalRequestConflict retries and succeeds
    client.fail_put_queue.append(_ClientError("ConditionalRequestConflict", 409))
    stored = store.put_immutable(b'{"id": 1}', extension="json")
    assert stored.already_existed is False
    assert client.put_calls == 2

    # Exhausted 409 retries re-raise
    client2 = _FakeS3Client()
    store2 = S3SnapshotStore(bucket="opp-snapshots", client=client2, max_bytes=1024)
    for _ in range(4):
        client2.fail_put_queue.append(_ClientError("ConditionalRequestConflict", 409))
    with pytest.raises(_ClientError, match="ConditionalRequestConflict"):
        store2.put_immutable(b'{"id": 2}', extension="json")

    # Arbitrary client error (403 AccessDenied) is NOT treated as existing object
    client3 = _FakeS3Client()
    store3 = S3SnapshotStore(bucket="opp-snapshots", client=client3, max_bytes=1024)
    client3.fail_put_queue.append(_ClientError("AccessDenied", 403))
    with pytest.raises(_ClientError, match="AccessDenied"):
        store3.put_immutable(b'{"id": 3}', extension="json")
    assert client3.put_calls == 1


def test_concurrent_immutable_writes(tmp_path: Path):
    raw = b'{"title": "Concurrent Write Test"}'

    local_store = LocalFileSnapshotStore(tmp_path, max_bytes=1024)
    with ThreadPoolExecutor(max_workers=6) as pool:
        local_results = list(
            pool.map(lambda _: local_store.put_immutable(raw, extension="json"), range(6))
        )
    assert sum(1 for r in local_results if not r.already_existed) == 1
    assert local_store.get_bytes(local_results[0].storage_uri) == raw

    s3_client = _FakeS3Client()
    s3_store = S3SnapshotStore(bucket="opp-snapshots", client=s3_client, max_bytes=1024)
    with ThreadPoolExecutor(max_workers=6) as pool:
        s3_results = list(
            pool.map(lambda _: s3_store.put_immutable(raw, extension="json"), range(6))
        )
    assert sum(1 for r in s3_results if not r.already_existed) == 1
    assert s3_store.get_bytes(s3_results[0].storage_uri) == raw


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
