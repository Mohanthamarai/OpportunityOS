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
