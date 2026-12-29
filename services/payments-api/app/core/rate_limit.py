import logging
import time
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import Depends, status

from app.core.exceptions import APIError
from app.core.redis import get_redis_client
from app.core.security import require_merchant
from app.db.models import Merchant

logger = logging.getLogger("app.rate_limit")

_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local requested = tonumber(ARGV[4])
local ttl = tonumber(ARGV[5])

local data = redis.call("HMGET", key, "tokens", "last_refill")
local tokens = tonumber(data[1])
local last_refill = tonumber(data[2])

if tokens == nil then
    tokens = capacity
    last_refill = now
else
    local elapsed = math.max(0, now - last_refill)
    tokens = math.min(capacity, tokens + (elapsed * refill_rate))
    last_refill = now
end

local allowed = 0
local retry_after = 0
if tokens >= requested then
    tokens = tokens - requested
    allowed = 1
else
    local missing = requested - tokens
    retry_after = math.ceil(missing / refill_rate)
end

redis.call(
    "HSET", key, "tokens", tostring(tokens), "last_refill", tostring(last_refill)
)
redis.call("EXPIRE", key, ttl)
return {allowed, retry_after}
"""


async def check_token_bucket(
    client: aioredis.Redis,
    *,
    key: str,
    capacity: int,
    refill_rate: float,
    requested: int = 1,
) -> tuple[bool, int]:
    """Execute atomic Redis Lua token bucket check; fail open if Redis errors."""
    ttl = max(60, int((capacity / max(refill_rate, 0.001)) * 2))
    try:
        result = await client.eval(  # type: ignore[misc]
            _TOKEN_BUCKET_LUA,
            1,
            key,
            capacity,
            refill_rate,
            time.time(),
            requested,
            ttl,
        )
        allowed = int(result[0]) == 1
        retry_after = int(result[1])
        return allowed, retry_after
    except Exception as exc:
        logger.warning("Redis rate limiter failed open", extra={"error": str(exc)})
        return True, 0


async def enforce_merchant_rate_limit(
    merchant: Annotated[Merchant, Depends(require_merchant)],
    redis_client: Annotated[aioredis.Redis, Depends(get_redis_client)],
) -> Merchant:
    """Enforce per-merchant global rate limit across API replicas."""
    from app.config import settings

    allowed, retry_after = await check_token_bucket(
        redis_client,
        key=f"rl:merchant:{merchant.id}",
        capacity=settings.rate_limit_capacity,
        refill_rate=settings.rate_limit_refill_per_second,
    )
    if not allowed:
        raise APIError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="RATE_LIMIT_EXCEEDED",
            message="Merchant rate limit exceeded",
            headers={"Retry-After": str(max(1, retry_after))},
        )
    return merchant
