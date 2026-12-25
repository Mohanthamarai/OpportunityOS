"""Phase 8.3.2 unit tests: S3/R2 immutable snapshot store and production Settings guards."""

import io

import pytest
from pydantic import ValidationError

from opportunityos.core.config import Settings
from opportunityos.core.ssrf import ResponseLimitError
from opportunityos.modules.ingestion.snapshot_store import S3SnapshotStore


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.put_calls = 0

    def head_object(self, Bucket: str, Key: str) -> dict:
        if (Bucket, Key) not in self.objects:
            raise FileNotFoundError(Key)
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **_kwargs) -> dict:
        self.put_calls += 1
        self.objects[(Bucket, Key)] = Body
        return {}

    def get_object(self, Bucket: str, Key: str) -> dict:
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


def test_s3_snapshot_store_immutable_roundtrip_and_limits():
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
    assert client.put_calls == 1
    assert first.redacted_headers.get("authorization") == "[REDACTED]"

    # Duplicate write MUST NOT overwrite existing object
    second = store.put_immutable(raw, extension="json")
    assert second.already_existed is True
    assert second.storage_uri == first.storage_uri
    assert client.put_calls == 1

    # Round-trip returns exact original bytes
    assert store.get_bytes(first.storage_uri) == raw

    # Mismatched bucket URI rejected
    with pytest.raises(ValueError):
        store.get_bytes("s3://other-bucket/prod/sha256/ab/cd.json.gz")

    # Payload exceeding max_bytes rejected
    with pytest.raises(ResponseLimitError):
        store.put_immutable(b"x" * 2048, extension="bin")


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
