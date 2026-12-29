import uuid
from collections.abc import AsyncGenerator, Generator

import pytest
import redis.asyncio as aioredis
from httpx import AsyncClient
from sqlalchemy import func, select, text
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from app.core.redis import build_idempotency_cache_key, get_redis_client
from app.core.security import hash_api_key
from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    LedgerTransaction,
    Merchant,
)
from app.db.session import build_session_factory


@pytest.fixture(scope="module")
def redis_url() -> Generator[str, None, None]:
    """Start a real Redis container for cache-aside integration tests."""
    container = (
        DockerContainer("redis:7-alpine")
        .with_exposed_ports(6379)
        .waiting_for(LogMessageWaitStrategy("Ready to accept connections"))
    )
    with container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


@pytest.fixture
async def cache_env(
    postgres_container: str,
    redis_url: str,
    client: AsyncClient,
) -> AsyncGenerator[dict[str, object], None]:
    """Seed merchant, funded accounts, and override Redis client dependency."""
    from app.main import app

    _ = client
    raw_key = "ll_test_redis_cache_key_123"
    merchant_id = uuid.uuid4()
    src_id = uuid.uuid4()
    dst_id = uuid.uuid4()

    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=merchant_id,
                    name="redis-cache-merchant",
                    api_key_hash=hash_api_key(raw_key),
                    is_active=True,
                )
            )
            session.add(
                Account(
                    id=src_id,
                    name="alice",
                    account_type=AccountType.LIABILITY,
                    currency="INR",
                )
            )
            session.add(
                AccountBalance(
                    account_id=src_id,
                    balance_minor=10_000,
                    version=0,
                    allow_negative=False,
                )
            )
            session.add(
                Account(
                    id=dst_id,
                    name="bob",
                    account_type=AccountType.LIABILITY,
                    currency="INR",
                )
            )
            session.add(
                AccountBalance(
                    account_id=dst_id,
                    balance_minor=0,
                    version=0,
                    allow_negative=False,
                )
            )

    redis_client = aioredis.from_url(redis_url, decode_responses=True)
    await redis_client.flushdb()

    async def _override_redis() -> AsyncGenerator[aioredis.Redis, None]:
        yield redis_client

    app.dependency_overrides[get_redis_client] = _override_redis
    try:
        yield {
            "merchant_id": merchant_id,
            "headers": {"X-API-Key": raw_key},
            "src_id": src_id,
            "dst_id": dst_id,
            "factory": factory,
            "redis": redis_client,
        }
    finally:
        app.dependency_overrides.pop(get_redis_client, None)
        await redis_client.flushdb()
        await redis_client.aclose()
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE payments, idempotency_keys, merchants, "
                    "account_balances, ledger_entries, ledger_transactions, accounts"
                )
            )
        await engine.dispose()


async def test_redis_cache_hit_avoids_db_idempotency_read(
    client: AsyncClient,
    cache_env: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify completed response is cached with TTL and hits skip Postgres."""
    idem_key = "cache-hit-order-1"
    headers = {
        **dict(cache_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": idem_key,
    }
    payload = {
        "source_account_id": str(cache_env["src_id"]),
        "destination_account_id": str(cache_env["dst_id"]),
        "amount": 2500,
        "currency": "INR",
    }

    r1 = await client.post("/v1/payments", headers=headers, json=payload)
    assert r1.status_code == 201

    redis_client: aioredis.Redis = cache_env["redis"]  # type: ignore[assignment]
    merchant_id: uuid.UUID = cache_env["merchant_id"]  # type: ignore[assignment]
    redis_key = build_idempotency_cache_key(merchant_id, idem_key)
    ttl = await redis_client.ttl(redis_key)
    assert ttl > 0

    # Block the DB idempotency/payment path to prove the cache hit never touches it
    async def _fail_if_db_called(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("DB idempotency path must not be called on Redis hit")

    monkeypatch.setattr(
        "app.api.v1.payments.create_idempotent_payment", _fail_if_db_called
    )

    r2 = await client.post("/v1/payments", headers=headers, json=payload)
    assert r2.status_code == 201
    assert r2.json() == r1.json()

    # Mismatched payload on cache hit still returns 422
    r3 = await client.post(
        "/v1/payments",
        headers=headers,
        json={**payload, "amount": 9999},
    )
    assert r3.status_code == 422
    assert r3.json()["error"]["code"] == "IDEMPOTENCY_PAYLOAD_MISMATCH"


async def test_flushing_redis_falls_back_to_db_and_preserves_correctness(
    client: AsyncClient, cache_env: dict[str, object]
) -> None:
    """Verify FLUSHDB falls back cleanly to Postgres and creates 1 transaction."""
    idem_key = "flush-fallback-order-1"
    headers = {
        **dict(cache_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": idem_key,
    }
    payload = {
        "source_account_id": str(cache_env["src_id"]),
        "destination_account_id": str(cache_env["dst_id"]),
        "amount": 3000,
        "currency": "INR",
    }

    r1 = await client.post("/v1/payments", headers=headers, json=payload)
    assert r1.status_code == 201

    redis_client: aioredis.Redis = cache_env["redis"]  # type: ignore[assignment]
    await redis_client.flushdb()

    # After flush, request misses Redis, falls back to Postgres, and re-caches
    r2 = await client.post("/v1/payments", headers=headers, json=payload)
    assert r2.status_code == 201
    assert r2.json() == r1.json()

    merchant_id: uuid.UUID = cache_env["merchant_id"]  # type: ignore[assignment]
    assert await redis_client.get(build_idempotency_cache_key(merchant_id, idem_key))

    factory = cache_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        assert tx_count == 1
