import gzip
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from opportunityos.core.ssrf import ResponseLimitError, redact_headers
from opportunityos.modules.ingestion.normalize import sha256_bytes


@dataclass(frozen=True)
class StoredSnapshot:
    storage_uri: str
    content_hash: str
    size_bytes: int
    is_compressed: bool
    already_existed: bool
    redacted_headers: dict[str, str]


class SnapshotStorage(ABC):
    """Pluggable immutable snapshot store (local disk now, S3/R2 later)."""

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
        """Retrieve exact original bytes for a stored snapshot URI."""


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
        return gzip.decompress(compressed)


class S3SnapshotStore(SnapshotStorage):
    """Immutable content-addressed S3 / Cloudflare R2 snapshot store.

    Accepts any boto3-compatible S3 client (``head_object``, ``put_object``,
    ``get_object``) so production uses R2/S3 while unit tests require no cloud
    credentials or live network access.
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

    def _object_exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
            return True
        except Exception as exc:
            # Handle botocore ClientError (404 / NoSuchKey / NotFound) cleanly
            response = getattr(exc, "response", None)
            if isinstance(response, dict):
                code = str(response.get("Error", {}).get("Code", ""))
                if code in {"404", "NoSuchKey", "NotFound"}:
                    return False
            if isinstance(exc, FileNotFoundError):
                return False
            raise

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

        already_existed = self._object_exists(key)
        if not already_existed:
            compressed = gzip.compress(raw_bytes, compresslevel=6)
            self.client.put_object(  # type: ignore[attr-defined]
                Bucket=self.bucket,
                Key=key,
                Body=compressed,
                ContentType="application/gzip",
                Metadata={"sha256": content_hash},
            )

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
        resp = self.client.get_object(Bucket=self.bucket, Key=key)  # type: ignore[attr-defined]
        body = resp["Body"]
        compressed = body.read() if hasattr(body, "read") else bytes(body)
        return gzip.decompress(compressed)


def build_snapshot_store(settings) -> SnapshotStorage:
    """Build configured snapshot store (local filesystem or S3/R2)."""
    if settings.snapshot_storage_backend == "s3":
        import boto3  # type: ignore[import-not-found]

        client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=settings.s3_secret_access_key,
        )
        return S3SnapshotStore(bucket=settings.s3_bucket, client=client)
    return LocalFileSnapshotStore(Path(settings.snapshot_local_dir))
