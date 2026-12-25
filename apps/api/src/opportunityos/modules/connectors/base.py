from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ConnectorType = Literal["api", "rss", "html", "playwright", "manual"]
PermissionStatus = Literal["official_api", "rss_public", "permitted", "pending", "blocked"]
APPROVED_PERMISSION_STATUSES = frozenset({"official_api", "rss_public", "permitted"})


class SourceConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: str
    name: str
    connector_key: str
    connector_version: str = "0.1.0"
    connector_type: ConnectorType
    base_url: str
    permission_status: PermissionStatus
    access_policy_approved: bool = False
    rate_limit_per_minute: int = Field(default=10, ge=1)
    timeout_seconds: float = Field(default=20.0, gt=0)
    max_response_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    auth_method: Literal["none", "api_key_header", "api_key_query", "bearer_env", "oauth2_env"] = (
        "none"
    )
    auth_env_key: str | None = None
    default_category_slugs: tuple[str, ...] = ()
    options: dict[str, Any] = Field(default_factory=dict)


class RawFetchPayload(BaseModel):
    """Unmodified payload returned by connector.fetch() before snapshot archival."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    source_url: str
    canonical_url: str
    fetched_at: datetime
    content_type: str
    raw_bytes: bytes
    content_hash: str
    http_status: int | None = None
    response_headers: dict[str, str] = Field(default_factory=dict)
    etag: str | None = None
    last_modified: str | None = None
    external_id: str | None = None


class ParsedRecord(BaseModel):
    """Intermediate source-specific parsed record emitted by connector.parse()."""

    model_config = ConfigDict(frozen=True)

    external_id: str | None = None
    source_url: str
    raw_fields: dict[str, Any] = Field(default_factory=dict)


class NormalizedCandidate(BaseModel):
    """Typed, source-independent candidate model. Unknown fields MUST remain None."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    external_id: str | None = None
    original_url: str
    canonical_url: str
    content_hash: str
    connector_version: str
    parser_version: str

    title: str
    summary: str | None = None
    description: str | None = None
    organizer_name: str | None = None
    official_url: str | None = None
    application_url: str | None = None
    category_slugs: list[str] = Field(default_factory=list)
    # None when source does not declare a supported language (never invent "en").
    language_code: str | None = None

    format: Literal["online", "in_person", "hybrid"] | None = None
    country_code: str | None = None
    region: str | None = None
    city: str | None = None
    is_global: bool = False

    starts_at: datetime | None = None
    ends_at: datetime | None = None
    deadline_at: datetime | None = None
    original_deadline_text: str | None = None
    timezone_hint: str | None = None

    reward_amount_min: Decimal | None = None
    reward_amount_max: Decimal | None = None
    reward_currency: str | None = None
    reward_interval: str | None = None
    reward_summary: str | None = None
    fee_amount: Decimal | None = None
    fee_currency: str | None = None
    eligibility_summary: str | None = None
    source_external_status: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class ConnectorHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    healthy: bool
    status_code: int | None = None
    message: str


class ConnectorValidationError(ValueError):
    """Raised when a normalized candidate fails deterministic validation."""


class SourcePermissionError(PermissionError):
    """Raised when attempting to run an unapproved or blocked source."""


class ConnectorError(RuntimeError):
    """Base error with retryable classification for connectors."""

    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "connector_error",
        retryable: bool | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        if retryable is not None:
            self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


class RateLimitError(ConnectorError):
    retryable = True

    def __init__(
        self, message: str = "Rate limit exceeded", *, retry_after_seconds: float | None = 60.0
    ) -> None:
        super().__init__(
            message,
            error_code="rate_limit",
            retryable=True,
            retry_after_seconds=retry_after_seconds,
        )


class TransientNetworkError(ConnectorError):
    retryable = True

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="transient_network", retryable=True)


class AuthConfigurationError(ConnectorError):
    retryable = False

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="auth_error", retryable=False)


class MalformedResponseError(ConnectorError):
    retryable = False

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="malformed_response", retryable=False)


class BaseConnector(ABC):
    """Common contract for API, RSS, Atom, JSON feed, and future permitted HTML connectors."""

    connector_key: str = "base"
    connector_version: str = "0.1.0"
    parser_version: str = "0.1.0"

    def __init__(self, config: SourceConfig) -> None:
        self.config = config
        self._next_cursor: str | None = None

    def validate_permission(self) -> None:
        if not self.config.access_policy_approved:
            raise SourcePermissionError(
                f"Source {self.config.source_id} does not have an approved access policy."
            )
        if self.config.permission_status not in APPROVED_PERMISSION_STATUSES:
            raise SourcePermissionError(
                f"Source {self.config.source_id} permission_status={self.config.permission_status!r} is not permitted."
            )

    @abstractmethod
    async def discover(self) -> list[str]:
        """Return candidate endpoint/item URLs to fetch."""

    @abstractmethod
    async def fetch(
        self,
        *,
        cursor: str | None = None,
        since: datetime | None = None,
    ) -> list[RawFetchPayload]:
        """Fetch raw permitted responses respecting SSRF, rate limits, and size caps."""

    @abstractmethod
    def parse(self, payload: RawFetchPayload) -> list[ParsedRecord]:
        """Parse a single raw payload into intermediate source-specific records."""

    @abstractmethod
    def normalize(
        self,
        record: ParsedRecord,
        payload: RawFetchPayload,
    ) -> NormalizedCandidate:
        """Normalize a parsed record into a typed NormalizedCandidate (NULL for unknown)."""

    def validate(self, candidate: NormalizedCandidate) -> NormalizedCandidate:
        """Deterministic validation before staging (never auto-publishes)."""
        if not candidate.title or not candidate.title.strip():
            raise ConnectorValidationError("Candidate title cannot be empty.")
        if not candidate.original_url.startswith(("http://", "https://")):
            raise ConnectorValidationError("Candidate original_url must be HTTP(S).")
        if candidate.country_code is not None and len(candidate.country_code) != 2:
            raise ConnectorValidationError("country_code must be ISO 3166-1 alpha-2 or None.")
        if candidate.reward_currency is not None and len(candidate.reward_currency) != 3:
            raise ConnectorValidationError("reward_currency must be ISO 4217 alpha-3 or None.")
        if (
            candidate.reward_amount_min is not None
            and candidate.reward_amount_max is not None
            and candidate.reward_amount_min > candidate.reward_amount_max
        ):
            raise ConnectorValidationError("reward_amount_min cannot exceed reward_amount_max.")
        return candidate

    def get_next_cursor(self) -> str | None:
        return self._next_cursor

    @abstractmethod
    async def health_check(self) -> ConnectorHealth:
        """Lightweight readiness/connectivity probe for the source."""
