import gzip
import os
import re
import time
import uuid
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from opportunityos.core.ssrf import ResponseLimitError, redact_headers
from opportunityos.modules.ingestion.normalize import sha256_bytes

DEFAULT_MAX_SNAPSHOT_BYTES = 5 * 1024 * 1024  # 5 MiB decompressed
DEFAULT_MAX_COMPRESSED_SNAPSHOT_BYTES = DEFAULT_MAX_SNAPSHOT_BYTES + 64 * 1024  # 5 MiB + 64 KiB
_READ_CHUNK_BYTES = 64 * 1024
_MAX_CONFLICT_RETRIES = 3

# Strict content-addressed object key format:
#   sha256/<2-hex-shard>/<64-hex-sha256>.<ext>.gz
_CONTENT_ADDRESS_KEY_RE = re.compile(r"^sha256/([0-9a-f]{2})/([0-9a-f]{64})\.([a-z0-9]{1,16})\.gz$")


class SnapshotIntegrityError(ValueError):
    """Raised when stored snapshot content fails integrity, gzip, or SHA-256 checks."""


def _parse_and_validate_content_address(rel_key: str) -> tuple[str, str]:
    """Validate that rel_key strictly conforms to sha256/<shard>/<sha256>.<ext>.gz.

    Returns (expected_sha256, extension). Raises SnapshotIntegrityError on any mismatch.
    """
    if not rel_key or "\\" in rel_key or rel_key.startswith("/") or rel_key.endswith("/"):
        raise SnapshotIntegrityError(f"Malformed snapshot key: {rel_key!r}")
    if ".." in rel_key.split("/"):
        raise SnapshotIntegrityError(f"Snapshot path traversal detected: {rel_key!r}")
    match = _CONTENT_ADDRESS_KEY_RE.fullmatch(rel_key)
    if match is None:
        raise SnapshotIntegrityError(
            f"Snapshot key does not conform to content-addressed format: {rel_key!r}"
        )
    shard, digest, ext = match.groups()
    if shard != digest[:2]:
        raise SnapshotIntegrityError(
            f"Snapshot shard {shard!r} does not match digest prefix {digest[:2]!r}."
        )
    return digest, ext


def _bounded_gunzip(compressed: bytes, max_bytes: int) -> bytes:
    """Decompress a single-member gzip payload with strict size and completion checks.

    Guarantees:
    - Enforces ``max_bytes`` incrementally to prevent zip-bomb memory exhaustion.
    - Rejects truncated streams (``eof`` must be True).
    - Rejects CRC32/header/deflate corruption (``zlib.error``).
    - Rejects unexpected trailing bytes and concatenated gzip members
      (``unused_data`` must be empty).
    """
    if not compressed:
        raise SnapshotIntegrityError("Empty gzip snapshot payload.")
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    chunks: list[bytes] = []
    total = 0
    offset = 0
    try:
        while offset < len(compressed):
            remaining = max_bytes - total
            piece = compressed[offset : offset + _READ_CHUNK_BYTES]
            offset += len(piece)
            out = decompressor.decompress(piece, max_length=remaining + 1)
            total += len(out)
            if total > max_bytes or decompressor.unconsumed_tail:
                raise SnapshotIntegrityError(
                    f"Decompressed snapshot exceeds maximum allowed size ({max_bytes} bytes)."
                )
            if out:
                chunks.append(out)
            if decompressor.eof:
                if offset < len(compressed) or decompressor.unused_data:
                    raise SnapshotIntegrityError(
                        "Unexpected trailing bytes or concatenated gzip member in snapshot."
                    )
                break
        if not decompressor.eof:
            raise SnapshotIntegrityError("Truncated gzip snapshot payload (missing EOF/trailer).")
        tail = decompressor.flush()
        total += len(tail)
        if total > max_bytes:
            raise SnapshotIntegrityError(
                f"Decompressed snapshot exceeds maximum allowed size ({max_bytes} bytes)."
            )
        if tail:
            chunks.append(tail)
        if decompressor.unused_data:
            raise SnapshotIntegrityError(
                "Unexpected trailing bytes or concatenated gzip member in snapshot."
            )
        return b"".join(chunks)
    except zlib.error as exc:
        raise SnapshotIntegrityError(f"Corrupt gzip snapshot payload: {exc}") from exc


def _read_stream_bounded(
    stream: object,
    *,
    max_compressed_bytes: int,
    declared_length: int | None = None,
    label: str = "snapshot",
) -> bytes:
    """Read a binary stream incrementally with a strict compressed-byte limit."""
    if declared_length is not None and declared_length > max_compressed_bytes:
        raise SnapshotIntegrityError(
            f"Compressed {label} size {declared_length} exceeds limit {max_compressed_bytes} bytes."
        )
    chunks: list[bytes] = []
    total = 0
    read_fn = getattr(stream, "read", None)
    if callable(read_fn):
        while True:
            remaining = max_compressed_bytes - total
            chunk = read_fn(min(_READ_CHUNK_BYTES, remaining + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_compressed_bytes:
                raise SnapshotIntegrityError(
                    f"Compressed {label} stream exceeds limit {max_compressed_bytes} bytes."
                )
            chunks.append(chunk)
        data = b"".join(chunks)
    else:
        data = bytes(stream)  # type: ignore[arg-type]
        if len(data) > max_compressed_bytes:
            raise SnapshotIntegrityError(
                f"Compressed {label} size {len(data)} exceeds limit {max_compressed_bytes} bytes."
            )
    if declared_length is not None and len(data) != declared_length:
        raise SnapshotIntegrityError(
            f"Truncated or mismatched {label} body: declared {declared_length} bytes, "
            f"read {len(data)} bytes."
        )
    return data


@dataclass(frozen=True)
class StoredSnapshot:
    storage_uri: str
    content_hash: str
    size_bytes: int
    is_compressed: bool
    already_existed: bool
    redacted_headers: dict[str, str]


class SnapshotStorage(ABC):
    """Pluggable immutable snapshot store (local disk for dev, S3/R2 for prod)."""

    @abstractmethod
    def put_immutable(
        self,
        raw_bytes: bytes,
        *,
        extension: str = "bin",
        headers: dict[str, str] | None = None,
    ) -> StoredSnapshot:
        """Persist raw bytes addressed by SHA-256 without overwriting existing snapshots."""

    @abstractmethod
    def get_bytes(self, storage_uri: str) -> bytes:
        """Retrieve exact verified original bytes for a stored snapshot URI."""


class LocalFileSnapshotStore(SnapshotStorage):
    """Gzipped content-addressed snapshot store for local development."""

    def __init__(
        self,
        root_dir: Path,
        *,
        max_bytes: int = DEFAULT_MAX_SNAPSHOT_BYTES,
        max_compressed_bytes: int | None = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.max_bytes = max_bytes
        self.max_compressed_bytes = (
            max_compressed_bytes if max_compressed_bytes is not None else max_bytes + 64 * 1024
        )

    def put_immutable(
        self,
        raw_bytes: bytes,
        *,
        extension: str = "bin",
        headers: dict[str, str] | None = None,
    ) -> StoredSnapshot:
        if len(raw_bytes) > self.max_bytes:
            raise ResponseLimitError(
                f"Snapshot payload size {len(raw_bytes)} exceeds limit {self.max_bytes} bytes."
            )

        content_hash = sha256_bytes(raw_bytes)
        safe_ext = "".join(ch for ch in extension.lower() if ch.isalnum())[:16] or "bin"
        rel_path = Path("sha256") / content_hash[:2] / f"{content_hash}.{safe_ext}.gz"
        storage_uri = f"file://{rel_path.as_posix()}"
        full_path = self.root_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)

        already_existed = full_path.exists()
        if not already_existed:
            compressed = gzip.compress(raw_bytes, compresslevel=6)
            if len(compressed) > self.max_compressed_bytes:
                raise ResponseLimitError(
                    f"Compressed snapshot size {len(compressed)} exceeds limit "
                    f"{self.max_compressed_bytes} bytes."
                )
            # Write to a unique temp file in the same directory, fsync, then atomically
            # hard-link into place. Unlike open("xb") + write(), readers and concurrent
            # writers can never observe an empty or partially written file at full_path,
            # and unlike os.replace(), os.link() never silently overwrites an existing file.
            tmp_path = full_path.parent / f".{content_hash}.{uuid.uuid4().hex}.tmp"
            try:
                with tmp_path.open("xb") as fh:
                    fh.write(compressed)
                    fh.flush()
                    os.fsync(fh.fileno())
                try:
                    os.link(tmp_path, full_path)
                except FileExistsError:
                    already_existed = True
            finally:
                tmp_path.unlink(missing_ok=True)

        if already_existed:
            # Verify compressed structure and decompressed SHA-256 before accepting reuse
            existing_bytes = self.get_bytes(storage_uri)
            if sha256_bytes(existing_bytes) != content_hash:
                raise SnapshotIntegrityError(
                    f"Existing local snapshot SHA-256 mismatch for {storage_uri!r}."
                )

        return StoredSnapshot(
            storage_uri=storage_uri,
            content_hash=content_hash,
            size_bytes=len(raw_bytes),
            is_compressed=True,
            already_existed=already_existed,
            redacted_headers=redact_headers(headers or {}),
        )

    def get_bytes(self, storage_uri: str) -> bytes:
        if not storage_uri.startswith("file://"):
            raise SnapshotIntegrityError(f"Unsupported local snapshot URI: {storage_uri!r}")
        rel = storage_uri.removeprefix("file://")
        expected_hash, _ = _parse_and_validate_content_address(rel)
        target = (self.root_dir / rel).resolve()
        if not target.is_relative_to(self.root_dir):
            raise SnapshotIntegrityError("Snapshot path traversal attempt detected.")
        file_size = target.stat().st_size
        if file_size > self.max_compressed_bytes:
            raise SnapshotIntegrityError(
                f"Compressed local snapshot size {file_size} exceeds limit "
                f"{self.max_compressed_bytes} bytes."
            )
        with target.open("rb") as fh:
            compressed = _read_stream_bounded(
                fh,
                max_compressed_bytes=self.max_compressed_bytes,
                declared_length=file_size,
                label="local snapshot",
            )
        data = _bounded_gunzip(compressed, self.max_bytes)
        if sha256_bytes(data) != expected_hash:
            raise SnapshotIntegrityError(f"Snapshot SHA-256 mismatch for {storage_uri!r}.")
        return data


class S3SnapshotStore(SnapshotStorage):
    """Immutable content-addressed S3 / Cloudflare R2 snapshot store.

    Conditional-write behaviour:
    - Uses ``IfNoneMatch='*'`` on ``put_object`` so concurrent writers cannot
      silently overwrite an existing object.
    - On ``412 PreconditionFailed`` (AWS S3 and Cloudflare R2), verifies both
      ``Metadata['sha256']`` and actual decompressed object content against the
      key hash before accepting ``already_existed=True``.
    - On ``409 ConditionalRequestConflict`` (AWS S3 concurrent create race),
      retries the conditional put up to ``_MAX_CONFLICT_RETRIES`` times with
      short bounded backoff.
    - Other client/server errors are re-raised immediately and never treated as
      evidence that an object exists.
    - Exact server-side race timing across S3-compatible providers cannot be
      guaranteed by the client adapter alone.
    """

    def __init__(
        self,
        *,
        bucket: str,
        client: object,
        prefix: str = "",
        max_bytes: int = DEFAULT_MAX_SNAPSHOT_BYTES,
        max_compressed_bytes: int | None = None,
    ) -> None:
        if not bucket or not bucket.strip():
            raise ValueError("S3 bucket name is required.")
        self.bucket = bucket.strip()
        self.client = client
        self.prefix = prefix.strip("/")
        self.max_bytes = max_bytes
        self.max_compressed_bytes = (
            max_compressed_bytes if max_compressed_bytes is not None else max_bytes + 64 * 1024
        )

    def _key_for(self, content_hash: str, safe_ext: str) -> str:
        rel = f"sha256/{content_hash[:2]}/{content_hash}.{safe_ext}.gz"
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def _extract_rel_key(self, storage_uri: str) -> tuple[str, str]:
        expected_prefix = f"s3://{self.bucket}/"
        if not storage_uri.startswith(expected_prefix):
            raise SnapshotIntegrityError(
                f"Unsupported or mismatched S3 snapshot URI: {storage_uri!r}"
            )
        full_key = storage_uri.removeprefix(expected_prefix)
        if not full_key or ".." in full_key.split("/") or "\\" in full_key:
            raise SnapshotIntegrityError(f"Invalid S3 snapshot key: {full_key!r}")
        if self.prefix:
            required = f"{self.prefix}/"
            if not full_key.startswith(required):
                raise SnapshotIntegrityError(
                    f"S3 snapshot key {full_key!r} is outside configured prefix {self.prefix!r}."
                )
            rel_key = full_key.removeprefix(required)
        else:
            rel_key = full_key
        expected_hash, _ = _parse_and_validate_content_address(rel_key)
        return full_key, expected_hash

    @staticmethod
    def _error_code_and_status(exc: Exception) -> tuple[str, int | None]:
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            code = str(response.get("Error", {}).get("Code", ""))
            status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            return code, status if isinstance(status, int) else None
        return "", None

    @classmethod
    def _is_precondition_failed(cls, exc: Exception) -> bool:
        code, status = cls._error_code_and_status(exc)
        return (
            code in {"PreconditionFailed", "412"}
            or status == 412
            or isinstance(exc, FileExistsError)
        )

    @classmethod
    def _is_conditional_conflict(cls, exc: Exception) -> bool:
        code, status = cls._error_code_and_status(exc)
        return code in {"ConditionalRequestConflict", "409"} or status == 409

    def _verify_existing_object(self, key: str, expected_hash: str) -> None:
        meta_resp = self.client.head_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
        raw_meta = meta_resp.get("Metadata") if isinstance(meta_resp, dict) else {}
        stored_hash = (raw_meta or {}).get("sha256")
        if stored_hash != expected_hash:
            raise SnapshotIntegrityError(
                f"Existing S3 snapshot metadata SHA-256 mismatch for key {key!r}: "
                f"expected {expected_hash}, got {stored_hash!r}."
            )
        # Never trust metadata alone: retrieve and verify actual decompressed content hash
        self.get_bytes(f"s3://{self.bucket}/{key}")

    def put_immutable(
        self,
        raw_bytes: bytes,
        *,
        extension: str = "bin",
        headers: dict[str, str] | None = None,
    ) -> StoredSnapshot:
        if len(raw_bytes) > self.max_bytes:
            raise ResponseLimitError(
                f"Snapshot payload size {len(raw_bytes)} exceeds limit {self.max_bytes} bytes."
            )

        content_hash = sha256_bytes(raw_bytes)
        safe_ext = "".join(ch for ch in extension.lower() if ch.isalnum())[:16] or "bin"
        key = self._key_for(content_hash, safe_ext)
        compressed = gzip.compress(raw_bytes, compresslevel=6)
        if len(compressed) > self.max_compressed_bytes:
            raise ResponseLimitError(
                f"Compressed snapshot size {len(compressed)} exceeds limit "
                f"{self.max_compressed_bytes} bytes."
            )

        already_existed = False
        for attempt in range(_MAX_CONFLICT_RETRIES + 1):
            try:
                self.client.put_object(  # type: ignore[attr-defined]
                    Bucket=self.bucket,
                    Key=key,
                    Body=compressed,
                    ContentType="application/gzip",
                    Metadata={"sha256": content_hash},
                    IfNoneMatch="*",
                )
                break
            except Exception as exc:
                if self._is_precondition_failed(exc):
                    already_existed = True
                    self._verify_existing_object(key, content_hash)
                    break
                if self._is_conditional_conflict(exc) and attempt < _MAX_CONFLICT_RETRIES:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise

        return StoredSnapshot(
            storage_uri=f"s3://{self.bucket}/{key}",
            content_hash=content_hash,
            size_bytes=len(raw_bytes),
            is_compressed=True,
            already_existed=already_existed,
            redacted_headers=redact_headers(headers or {}),
        )

    def get_bytes(self, storage_uri: str) -> bytes:
        key, expected_hash = self._extract_rel_key(storage_uri)
        resp = self.client.get_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
        body = resp["Body"]
        raw_len = resp.get("ContentLength") if isinstance(resp, dict) else None
        declared_length = (
            raw_len if isinstance(raw_len, int) and not isinstance(raw_len, bool) else None
        )
        try:
            compressed = _read_stream_bounded(
                body,
                max_compressed_bytes=self.max_compressed_bytes,
                declared_length=declared_length,
                label=f"S3 snapshot {key}",
            )
        finally:
            close_fn = getattr(body, "close", None)
            if callable(close_fn):
                close_fn()
        data = _bounded_gunzip(compressed, self.max_bytes)
        if sha256_bytes(data) != expected_hash:
            raise SnapshotIntegrityError(
                f"Snapshot SHA-256 mismatch on retrieval for {storage_uri!r}."
            )
        return data


_shared_store_lock = Lock()
_shared_store: SnapshotStorage | None = None


def build_snapshot_store(settings) -> SnapshotStorage:
    """Build configured snapshot store (local filesystem or S3/R2).

    Raises a clear RuntimeError if ``s3`` mode is selected without ``boto3``.
    Never falls back to local filesystem when ``s3`` mode is configured.
    """
    if settings.snapshot_storage_backend == "s3":
        if not (settings.s3_bucket and settings.s3_bucket.strip()):
            raise RuntimeError("s3_bucket must be configured when snapshot_storage_backend='s3'.")
        try:
            import boto3  # type: ignore[import-not-found]
            from botocore.config import Config  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "boto3 is required when snapshot_storage_backend='s3'. "
                "Install with: uv pip install '.[s3]'."
            ) from exc

        boto_cfg = Config(
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 3, "mode": "standard"},
            max_pool_connections=20,
        )
        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
            config=boto_cfg,
        )
        return S3SnapshotStore(bucket=settings.s3_bucket, client=client)
    return LocalFileSnapshotStore(Path(settings.snapshot_local_dir))


def get_shared_snapshot_store(settings) -> SnapshotStorage:
    """Return a process-wide reused SnapshotStorage instance."""
    global _shared_store
    with _shared_store_lock:
        if _shared_store is None:
            _shared_store = build_snapshot_store(settings)
        return _shared_store


def reset_shared_snapshot_store() -> None:
    """Clear cached snapshot store (for tests and graceful reconfiguration)."""
    global _shared_store
    with _shared_store_lock:
        _shared_store = None
