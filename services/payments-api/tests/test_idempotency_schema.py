import json
import uuid
from collections.abc import AsyncGenerator

import asyncpg
import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import hash_api_key
from app.db.models import Merchant
from app.db.session import build_session_factory


@pytest.fixture
async def merchant_headers(
    postgres_container: str,
) -> AsyncGenerator[dict[str, str], None]:
    """Seed an active merchant and return valid X-API-Key headers."""
    raw_key = "ll_test_idem_schema_key_123"
    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="idem-schema-merchant",
                    api_key_hash=hash_api_key(raw_key),
                    is_active=True,
                )
            )
    try:
        yield {"X-API-Key": raw_key}
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("TRUNCATE TABLE payments, idempotency_keys, merchants")
            )
        await engine.dispose()


@pytest.mark.parametrize("bad_header", [None, "", "   "])
async def test_missing_idempotency_key_returns_400(
    client: AsyncClient,
    merchant_headers: dict[str, str],
    bad_header: str | None,
) -> None:
    """Verify POST /v1/payments returns 400 when Idempotency-Key is missing/blank."""
    headers = dict(merchant_headers)
    if bad_header is not None:
        headers["Idempotency-Key"] = bad_header

    resp = await client.post(
        "/v1/payments",
        headers=headers,
        json={
            "source_account_id": str(uuid.uuid4()),
            "destination_account_id": str(uuid.uuid4()),
            "amount": 1000,
            "currency": "INR",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "MISSING_IDEMPOTENCY_KEY"


async def test_idempotency_keys_composite_pk_and_jsonb(
    db_conn: asyncpg.Connection,
) -> None:
    """Verify (merchant_id, key) PK isolates merchants and blocks duplicates."""
    m1 = uuid.uuid4()
    m2 = uuid.uuid4()
    await db_conn.execute(
        """
        INSERT INTO merchants (id, name, api_key_hash, is_active)
        VALUES
            ($1, 'm1', $2, true),
            ($3, 'm2', $4, true)
        """,
        m1,
        hash_api_key("m1-key"),
        m2,
        hash_api_key("m2-key"),
    )

    payload = json.dumps({"id": str(uuid.uuid4()), "status": "PENDING"})

    # Same key for two different merchants is allowed
    await db_conn.execute(
        """
        INSERT INTO idempotency_keys
            (merchant_id, key, request_hash, status, response_code, response_body)
        VALUES ($1, 'order-1', 'abc123', 'COMPLETED', 201, $2::jsonb)
        """,
        m1,
        payload,
    )
    await db_conn.execute(
        """
        INSERT INTO idempotency_keys
            (merchant_id, key, request_hash, status, response_code, response_body)
        VALUES ($1, 'order-1', 'def456', 'IN_PROGRESS', NULL, NULL)
        """,
        m2,
    )

    # Duplicate (merchant_id, key) for the same merchant is rejected by PK
    with pytest.raises(asyncpg.UniqueViolationError):
        await db_conn.execute(
            """
            INSERT INTO idempotency_keys
                (merchant_id, key, request_hash, status)
            VALUES ($1, 'order-1', 'abc123', 'IN_PROGRESS')
            """,
            m1,
        )
