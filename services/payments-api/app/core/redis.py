import json
import logging
import uuid
from collections.abc import AsyncGenerator
from typing import Any

import redis.asyncio as aioredis

logger = logging.getLogger("app.redis")


async def get_redis_client() -> AsyncGenerator[aioredis.Redis, None]:
    """Yield an async Redis client configured from settings.redis_url."""
    from app.config import settings

    client = aioredis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=1.0,
    )
    try:
        yield client
    finally:
        await client.aclose()


def build_idempotency_cache_key(merchant_id: uuid.UUID, key: str) -> str:
    """Build the Redis cache key for a merchant's idempotency record."""
    return f"idem:{merchant_id}:{key}"


async def get_cached_idempotency(
    client: aioredis.Redis,
    *,
    merchant_id: uuid.UUID,
    key: str,
) -> dict[str, Any] | None:
    """Fetch a cached idempotency payload from Redis, failing open on errors."""
    cache_key = build_idempotency_cache_key(merchant_id, key)
    try:
        raw = await client.get(cache_key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception as exc:
        logger.warning("Redis idempotency cache read failed", extra={"error": str(exc)})
        return None


async def set_cached_idempotency(
    client: aioredis.Redis,
    *,
    merchant_id: uuid.UUID,
    key: str,
    request_hash: str,
    response_code: int,
    response_body: dict[str, Any],
    ttl_seconds: int,
) -> None:
    """Store a completed idempotency response in Redis with EX TTL."""
    cache_key = build_idempotency_cache_key(merchant_id, key)
    payload = json.dumps(
        {
            "request_hash": request_hash,
            "response_code": response_code,
            "response_body": response_body,
        }
    )
    try:
        await client.set(cache_key, payload, ex=ttl_seconds)
    except Exception as exc:
        logger.warning(
            "Redis idempotency cache write failed", extra={"error": str(exc)}
        )
