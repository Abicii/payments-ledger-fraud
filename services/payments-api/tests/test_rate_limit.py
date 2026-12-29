import asyncio
import uuid
from collections.abc import AsyncGenerator, Generator

import pytest
import redis.asyncio as aioredis
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from app.api.v1.payments import router as payments_router
from app.core.exceptions import APIError
from app.core.redis import get_redis_client
from app.core.security import hash_api_key
from app.db.models import Merchant
from app.db.session import build_session_factory, get_session
from app.middleware import RequestContextMiddleware


@pytest.fixture(scope="module")
def rate_limit_redis_url() -> Generator[str, None, None]:
    """Start a real Redis container shared across simulated API replicas."""
    container = (
        DockerContainer("redis:7-alpine")
        .with_exposed_ports(6379)
        .waiting_for(LogMessageWaitStrategy("Ready to accept connections"))
    )
    with container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(6379)
        yield f"redis://{host}:{port}/0"


def _build_replica_app(
    postgres_url: str, redis_client: aioredis.Redis
) -> tuple[FastAPI, object]:
    """Build an independent FastAPI replica app wired to shared Postgres & Redis."""
    from app.main import api_error_handler

    replica = FastAPI()
    replica.add_middleware(RequestContextMiddleware)
    replica.add_exception_handler(APIError, api_error_handler)
    replica.include_router(payments_router)

    engine, factory = build_session_factory(postgres_url)

    async def _override_session() -> AsyncGenerator:
        async with factory() as session:
            yield session

    async def _override_redis() -> AsyncGenerator[aioredis.Redis, None]:
        yield redis_client

    replica.dependency_overrides[get_session] = _override_session
    replica.dependency_overrides[get_redis_client] = _override_redis
    return replica, engine


async def test_burst_across_two_replicas_enforces_global_rate_limit(
    postgres_container: str,
    rate_limit_redis_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify 12-request burst across 2 replicas enforces global capacity=6."""
    from app.config import settings

    monkeypatch.setattr(settings, "rate_limit_capacity", 6)
    monkeypatch.setattr(settings, "rate_limit_refill_per_second", 0.01)

    key_m1 = "ll_test_rl_merchant_1"
    key_m2 = "ll_test_rl_merchant_2"
    seed_engine, seed_factory = build_session_factory(postgres_container)
    async with seed_factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="rl-merchant-1",
                    api_key_hash=hash_api_key(key_m1),
                    is_active=True,
                )
            )
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="rl-merchant-2",
                    api_key_hash=hash_api_key(key_m2),
                    is_active=True,
                )
            )

    redis_client = aioredis.from_url(rate_limit_redis_url, decode_responses=True)
    await redis_client.flushdb()

    replica_1, eng_1 = _build_replica_app(postgres_container, redis_client)
    replica_2, eng_2 = _build_replica_app(postgres_container, redis_client)

    try:
        async with (
            AsyncClient(
                transport=ASGITransport(app=replica_1), base_url="http://replica1"
            ) as c1,
            AsyncClient(
                transport=ASGITransport(app=replica_2), base_url="http://replica2"
            ) as c2,
        ):
            # Fire 12 concurrent requests split 6/6 across two independent replicas
            tasks = []
            for idx in range(12):
                client = c1 if idx % 2 == 0 else c2
                tasks.append(
                    client.get(
                        f"/v1/payments/{uuid.uuid4()}",
                        headers={"X-API-Key": key_m1},
                    )
                )
            responses = await asyncio.gather(*tasks)

            allowed = [r for r in responses if r.status_code == 404]
            limited = [r for r in responses if r.status_code == 429]

            assert len(allowed) == 6
            assert len(limited) == 6
            for resp in limited:
                assert resp.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
                assert int(resp.headers["retry-after"]) >= 1

            # Second merchant has its own independent token bucket
            r_other = await c2.get(
                f"/v1/payments/{uuid.uuid4()}",
                headers={"X-API-Key": key_m2},
            )
            assert r_other.status_code == 404
    finally:
        await redis_client.flushdb()
        await redis_client.aclose()
        await eng_1.dispose()  # type: ignore[attr-defined]
        await eng_2.dispose()  # type: ignore[attr-defined]
        async with seed_engine.begin() as conn:
            await conn.execute(
                text("TRUNCATE TABLE payments, idempotency_keys, merchants")
            )
        await seed_engine.dispose()
