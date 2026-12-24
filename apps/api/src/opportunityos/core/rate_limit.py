import asyncio
import time
from dataclasses import dataclass

from opportunityos.modules.connectors.base import RateLimitError

# Atomic Redis Lua token bucket:
# KEYS[1] = bucket key
# ARGV[1] = capacity, ARGV[2] = refill_rate_per_sec, ARGV[3] = now_seconds, ARGV[4] = requested
# Returns {allowed (1|0), retry_after_seconds_float_str}
_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local requested = tonumber(ARGV[4])

local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local last_ts = tonumber(data[2])

if tokens == nil or last_ts == nil then
    tokens = capacity
    last_ts = now
else
    local elapsed = math.max(0, now - last_ts)
    tokens = math.min(capacity, tokens + (elapsed * refill_rate))
    last_ts = now
end

if tokens >= requested then
    tokens = tokens - requested
    redis.call('HMSET', key, 'tokens', tokens, 'ts', last_ts)
    redis.call('EXPIRE', key, math.max(60, math.ceil(capacity / refill_rate) * 2))
    return {1, "0"}
else
    local retry_after = (requested - tokens) / refill_rate
    redis.call('HMSET', key, 'tokens', tokens, 'ts', last_ts)
    redis.call('EXPIRE', key, math.max(60, math.ceil(capacity / refill_rate) * 2))
    return {0, tostring(retry_after)}
end
"""


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: float = 0.0


class AsyncTokenBucketLimiter:
    """Per-source in-process async token bucket (local dev / single-process testing)."""

    def __init__(self) -> None:
        self._state: dict[str, tuple[float, float]] = {}
        self._lock = asyncio.Lock()

    async def try_acquire(
        self, key: str, rate_per_minute: int, burst: int | None = None
    ) -> RateLimitDecision:
        rpm = max(1, rate_per_minute)
        refill_per_sec = rpm / 60.0
        capacity = float(max(1, burst if burst is not None else min(rpm, 5)))
        async with self._lock:
            now = time.monotonic()
            tokens, last_ts = self._state.get(key, (capacity, now))
            tokens = min(capacity, tokens + (now - last_ts) * refill_per_sec)
            if tokens >= 1.0:
                self._state[key] = (tokens - 1.0, now)
                return RateLimitDecision(allowed=True, retry_after_seconds=0.0)
            retry_after = (1.0 - tokens) / refill_per_sec
            self._state[key] = (tokens, now)
            return RateLimitDecision(allowed=False, retry_after_seconds=retry_after)

    async def acquire(self, key: str, rate_per_minute: int) -> float:
        waited = 0.0
        while True:
            decision = await self.try_acquire(key, rate_per_minute)
            if decision.allowed:
                return waited
            await asyncio.sleep(decision.retry_after_seconds)
            waited += decision.retry_after_seconds


class RedisTokenBucketLimiter:
    """Distributed atomic Redis token bucket shared across Celery workers.

    Fails closed (raises RateLimitError) during Redis outages so workers never
    emit uncontrolled request bursts to external APIs.
    """

    def __init__(self, redis_client, *, key_prefix: str = "opportunityos:rl:") -> None:
        self._redis = redis_client
        self._key_prefix = key_prefix

    async def try_acquire(
        self,
        source_id: str,
        rate_per_minute: int,
        *,
        burst: int | None = None,
    ) -> RateLimitDecision:
        rpm = max(1, rate_per_minute)
        refill_per_sec = rpm / 60.0
        capacity = float(max(1, burst if burst is not None else min(rpm, 5)))
        key = f"{self._key_prefix}{source_id}"
        now = time.time()

        try:
            result = await self._redis.eval(
                _TOKEN_BUCKET_LUA,
                1,
                key,
                capacity,
                refill_per_sec,
                now,
                1.0,
            )
            allowed = bool(int(result[0]))
            retry_after = float(result[1])
            return RateLimitDecision(allowed=allowed, retry_after_seconds=retry_after)
        except Exception as exc:
            # Fail closed during Redis outage: never burst external sources
            raise RateLimitError(
                f"Rate limiter unavailable (Redis error): {exc}",
                retry_after_seconds=30.0,
            ) from exc
