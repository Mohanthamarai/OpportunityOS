import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from time import monotonic
from typing import Any
from uuid import uuid4


class AIGatewayError(RuntimeError):
    """Normalized provider-independent AI gateway error."""

    retryable: bool = False

    def __init__(self, message: str, *, error_code: str = "ai_error", retryable: bool = False):
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


class AITimeoutError(AIGatewayError):
    def __init__(self, message: str = "AI provider request timed out.") -> None:
        super().__init__(message, error_code="ai_timeout", retryable=True)


class AIRateLimitError(AIGatewayError):
    def __init__(self, message: str = "AI provider rate limit hit.") -> None:
        super().__init__(message, error_code="ai_rate_limit", retryable=True)


class AIProviderUnavailableError(AIGatewayError):
    def __init__(self, message: str = "AI provider unavailable.") -> None:
        super().__init__(message, error_code="ai_unavailable", retryable=True)


class AIInvalidResponseError(AIGatewayError):
    def __init__(self, message: str = "AI provider returned invalid JSON.") -> None:
        super().__init__(message, error_code="ai_invalid_response", retryable=False)


@dataclass(frozen=True)
class LLMResponse:
    provider: str
    model: str
    parsed_json: dict[str, Any]
    input_tokens: int | None = None
    output_tokens: int | None = None
    request_id: str | None = None
    latency_ms: int | None = None
    estimated_cost_usd: Decimal | None = None


class BaseLLMProvider(ABC):
    """Replaceable gateway contract. All AI output is untrusted until validated."""

    provider_name: str = "unknown"
    model_name: str = "unknown"

    @abstractmethod
    async def extract_structured(
        self,
        *,
        system_prompt: str,
        untrusted_source_text: str,
        json_schema: dict[str, Any],
    ) -> LLMResponse:
        """Return untrusted JSON matching json_schema; caller must validate & ground evidence."""


class DisabledLLMProvider(BaseLLMProvider):
    provider_name = "disabled"
    model_name = "none"

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        untrusted_source_text: str,
        json_schema: dict[str, Any],
    ) -> LLMResponse:
        raise AIProviderUnavailableError(
            "AI gateway is disabled (AI_PROVIDER=disabled). Configure a provider to run extraction."
        )


class AIGateway:
    """Central wrapper providing concurrency limits, timeouts, retries, and cost tracking."""

    def __init__(
        self,
        provider: BaseLLMProvider,
        *,
        timeout_seconds: float = 45.0,
        max_retries: int = 2,
        max_concurrency: int = 4,
        input_cost_per_1m_usd: float | None = None,
        output_cost_per_1m_usd: float | None = None,
    ) -> None:
        self._provider = provider
        self._timeout = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._in_price = input_cost_per_1m_usd
        self._out_price = output_cost_per_1m_usd

    def _estimate_cost(self, in_tok: int | None, out_tok: int | None) -> Decimal | None:
        if self._in_price is None or self._out_price is None:
            return None
        if in_tok is None or out_tok is None:
            return None
        cost = (in_tok / 1_000_000.0) * self._in_price + (out_tok / 1_000_000.0) * self._out_price
        return Decimal(f"{cost:.6f}")

    async def extract(
        self,
        *,
        system_prompt: str,
        untrusted_source_text: str,
        json_schema: dict[str, Any],
    ) -> tuple[LLMResponse, int]:
        """Run bounded, traced extraction. Returns (LLMResponse, retry_count)."""
        request_id = str(uuid4())
        last_error: AIGatewayError | None = None

        async with self._semaphore:
            for attempt in range(self._max_retries + 1):
                started = monotonic()
                try:
                    resp = await asyncio.wait_for(
                        self._provider.extract_structured(
                            system_prompt=system_prompt,
                            untrusted_source_text=untrusted_source_text,
                            json_schema=json_schema,
                        ),
                        timeout=self._timeout,
                    )
                    latency_ms = int((monotonic() - started) * 1000)
                    enriched = LLMResponse(
                        provider=resp.provider,
                        model=resp.model,
                        parsed_json=resp.parsed_json,
                        input_tokens=resp.input_tokens,
                        output_tokens=resp.output_tokens,
                        request_id=resp.request_id or request_id,
                        latency_ms=latency_ms,
                        estimated_cost_usd=self._estimate_cost(
                            resp.input_tokens, resp.output_tokens
                        ),
                    )
                    return enriched, attempt
                except TimeoutError as exc:
                    last_error = AITimeoutError(f"AI call timed out after {self._timeout}s.")
                    if attempt >= self._max_retries:
                        raise last_error from exc
                except AIGatewayError as exc:
                    last_error = exc
                    if not exc.retryable or attempt >= self._max_retries:
                        raise
                await asyncio.sleep(min(2.0, 0.25 * (2**attempt)))

        assert last_error is not None
        raise last_error
