import gzip
import re
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from opportunityos.core.ssrf import ResponseLimitError, redact_headers
from opportunityos.modules.ingestion.normalize import sha256_bytes

_HASH_FROM_KEY_RE = re.compile(r"/([0-9a-f]{64})\.[a-z0-9]+\.gz$")


class SnapshotIntegrityError(ValueError):
    """Raised when stored snapshot content fails integrity, gzip, or SHA-256 checks."""


def _bounded_gunzip(compressed: bytes, max_bytes: int) -> bytes:
    """Decompress gzip bytes enforcing a strict upper bound to prevent zip bombs."""
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        data = decompressor.decompress(compressed, max_length=max_bytes + 1)
        if decompressor.unconsumed_tail or len(data) > max_bytes:
            raise SnapshotIntegrityError(
                f"Decompressed snapshot exceeds maximum allowed size ({max_bytes} bytes)."
            )
        tail = decompressor.flush()
        if len(data) + len(tail) > max_bytes:
            raise SnapshotIntegrityError(
                f"Decompressed snapshot exceeds maximum allowed size ({max_bytes} bytes)."
            )
        return data + tail
    except zlib.error as exc:
        raise SnapshotIntegrityError(f"Corrupt gzip snapshot payload: {exc}") from exc


def _extract_expected_hash(key_or_uri: str) -> str | None:
    m = _HASH_FROM_KEY_RE.search(key_or_uri)
    return m.group(1) if m else None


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

    def __init__(self, root_dir: Path, *, max_bytes: int = 5 * 1024 * 1024) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.max_bytes = max_bytes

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
        safe_ext = "".join(ch for ch in extension.lower() if ch.isalnum()) or "bin"
        rel_path = Path("sha256") / content_hash[:2] / f"{content_hash}.{safe_ext}.gz"
        full_path = self.root_dir / rel_path
        full_path.parent.mkdir(parents=True, exist_ok=True)

        already_existed = full_path.exists()
        if not already_existed:
            compressed = gzip.compress(raw_bytes, compresslevel=6)
            # Atomic exclusive create guarantees immutability (never silently overwrite)
            try:
                with full_path.open("xb") as fh:
                    fh.write(compressed)
            except FileExistsError:
                already_existed = True

        return StoredSnapshot(
            storage_uri=f"file://{rel_path.as_posix()}",
            content_hash=content_hash,
            size_bytes=len(raw_bytes),
            is_compressed=True,
            already_existed=already_existed,
            redacted_headers=redact_headers(headers or {}),
        )

    def get_bytes(self, storage_uri: str) -> bytes:
        if not storage_uri.startswith("file://"):
            raise ValueError(f"Unsupported local snapshot URI: {storage_uri!r}")
        rel = storage_uri.removeprefix("file://")
        target = (self.root_dir / rel).resolve()
        if not target.is_relative_to(self.root_dir):
            raise ValueError("Snapshot path traversal attempt detected.")
        compressed = target.read_bytes()
        data = _bounded_gunzip(compressed, self.max_bytes)
        expected = _extract_expected_hash(rel)
        if expected is not None and sha256_bytes(data) != expected:
            raise SnapshotIntegrityError(f"Snapshot SHA-256 mismatch for {storage_uri!r}.")
        return data


class S3SnapshotStore(SnapshotStorage):
    """Immutable content-addressed S3 / Cloudflare R2 snapshot store.

    Uses atomic conditional create-only ``IfNoneMatch='*'`` on ``put_object`` so
    concurrent writers cannot silently overwrite an existing object. On conflict
    (``PreconditionFailed`` / 412), verifies ``Metadata['sha256']`` before accepting.
    """

    def __init__(
        self,
        *,
        bucket: str,
        client: object,
        prefix: str = "",
        max_bytes: int = 5 * 1024 * 1024,
    ) -> None:
        if not bucket or not bucket.strip():
            raise ValueError("S3 bucket name is required.")
        self.bucket = bucket.strip()
        self.client = client
        self.prefix = prefix.strip("/")
        self.max_bytes = max_bytes

    def _key_for(self, content_hash: str, safe_ext: str) -> str:
        rel = f"sha256/{content_hash[:2]}/{content_hash}.{safe_ext}.gz"
        return f"{self.prefix}/{rel}" if self.prefix else rel

    @staticmethod
    def _is_precondition_failed(exc: Exception) -> bool:
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            code = str(response.get("Error", {}).get("Code", ""))
            http_status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in {"PreconditionFailed", "412"} or http_status == 412:
                return True
        return isinstance(exc, FileExistsError)

    def _verify_existing_metadata(self, key: str, expected_hash: str) -> None:
        meta_resp = self.client.head_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
        raw_meta = meta_resp.get("Metadata") if isinstance(meta_resp, dict) else {}
        stored_hash = (raw_meta or {}).get("sha256")
        if stored_hash != expected_hash:
            raise SnapshotIntegrityError(
                f"Existing S3 snapshot metadata SHA-256 mismatch for key {key!r}: "
                f"expected {expected_hash}, got {stored_hash!r}."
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
        safe_ext = "".join(ch for ch in extension.lower() if ch.isalnum()) or "bin"
        key = self._key_for(content_hash, safe_ext)
        compressed = gzip.compress(raw_bytes, compresslevel=6)

        already_existed = False
        try:
            self.client.put_object(  # type: ignore[attr-defined]
                Bucket=self.bucket,
                Key=key,
                Body=compressed,
                ContentType="application/gzip",
                Metadata={"sha256": content_hash},
                IfNoneMatch="*",
            )
        except Exception as exc:
            if not self._is_precondition_failed(exc):
                raise
            already_existed = True
            self._verify_existing_metadata(key, content_hash)

        return StoredSnapshot(
            storage_uri=f"s3://{self.bucket}/{key}",
            content_hash=content_hash,
            size_bytes=len(raw_bytes),
            is_compressed=True,
            already_existed=already_existed,
            redacted_headers=redact_headers(headers or {}),
        )

    def get_bytes(self, storage_uri: str) -> bytes:
        expected_prefix = f"s3://{self.bucket}/"
        if not storage_uri.startswith(expected_prefix):
            raise ValueError(f"Unsupported or mismatched S3 snapshot URI: {storage_uri!r}")
        key = storage_uri.removeprefix(expected_prefix)
        if not key or ".." in key.split("/"):
            raise ValueError(f"Invalid S3 snapshot key: {key!r}")
        resp = self.client.get_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
        body = resp["Body"]
        compressed = body.read() if hasattr(body, "read") else bytes(body)
        data = _bounded_gunzip(compressed, self.max_bytes)
        expected = _extract_expected_hash(key)
        if expected is not None and sha256_bytes(data) != expected:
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
