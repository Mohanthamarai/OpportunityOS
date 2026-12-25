"""Phase 8.6 — Opt-in Live AWS S3 / Cloudflare R2 Conditional-Write Smoke Test.

Never runs in ordinary CI. Requires explicit opt-in via environment variables:
    RUN_LIVE_S3_SMOKE_TEST=1 \
    S3_BUCKET=<bucket> \
    S3_ENDPOINT_URL=<https://...r2.cloudflarestorage.com> \
    S3_REGION=auto \
    S3_ACCESS_KEY_ID=<key> \
    S3_SECRET_ACCESS_KEY=<secret> \
      uv run python scripts/smoke_test_snapshot_storage.py

Verifies:
1. Initial create-only upload via IfNoneMatch='*'.
2. Round-trip retrieval with bounded reads, strict gzip, and SHA-256 verification.
3. Duplicate write conflict (412 PreconditionFailed) accepting only after metadata +
   decompressed content verification (already_existed=True).
4. Cleanup of the single synthetic probe object in finally:.

Never prints credentials or secrets.
"""

from __future__ import annotations

import os
import sys
import uuid

from opportunityos.core.config import Settings
from opportunityos.modules.ingestion.snapshot_store import S3SnapshotStore, build_snapshot_store


def main() -> None:
    if os.environ.get("RUN_LIVE_S3_SMOKE_TEST") != "1":
        print(
            "Skipped: set RUN_LIVE_S3_SMOKE_TEST=1 and S3_* env vars to run live smoke test.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    bucket = (os.environ.get("S3_BUCKET") or "").strip()
    if not bucket:
        raise RuntimeError("S3_BUCKET is required.")

    settings = Settings(
        snapshot_storage_backend="s3",
        s3_bucket=bucket,
        s3_endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None,
        s3_region=os.environ.get("S3_REGION") or "auto",
        s3_access_key_id=os.environ.get("S3_ACCESS_KEY_ID") or None,
        s3_secret_access_key=os.environ.get("S3_SECRET_ACCESS_KEY") or None,
    )

    store = build_snapshot_store(settings)
    if not isinstance(store, S3SnapshotStore):
        raise RuntimeError("Expected S3SnapshotStore when snapshot_storage_backend='s3'.")

    # Isolate probe under a disposable prefix so real snapshots are never touched.
    probe_prefix = f"smoke-test/{uuid.uuid4().hex}"
    probe_store = S3SnapshotStore(bucket=store.bucket, client=store.client, prefix=probe_prefix)
    payload = f'{{"opportunityos_smoke_test": "{probe_prefix}"}}'.encode()
    created_key: str | None = None

    try:
        first = probe_store.put_immutable(payload, extension="json")
        created_key = first.storage_uri.removeprefix(f"s3://{probe_store.bucket}/")
        assert first.already_existed is False, "Expected first probe write to create a new object."
        print(f"OK create-only put_immutable: {first.storage_uri}")

        fetched = probe_store.get_bytes(first.storage_uri)
        assert fetched == payload, "Retrieved bytes did not match uploaded payload."
        print("OK bounded read + strict gzip + SHA-256 verification")

        second = probe_store.put_immutable(payload, extension="json")
        assert second.already_existed is True, "Expected duplicate write to hit 412 and verify."
        assert second.storage_uri == first.storage_uri
        print("OK conditional conflict (IfNoneMatch='*') verified metadata + content")
    finally:
        if created_key is not None:
            try:
                probe_store.client.delete_object(Bucket=probe_store.bucket, Key=created_key)  # type: ignore[attr-defined]
                print(f"OK cleaned up probe object: {created_key}")
            except Exception as exc:
                print(f"WARN failed to delete probe object {created_key}: {exc}", file=sys.stderr)

    print("LIVE_S3_SMOKE_TEST_PASSED")


if __name__ == "__main__":
    main()
