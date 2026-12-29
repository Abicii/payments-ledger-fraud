import logging
import uuid
from collections.abc import AsyncGenerator

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import hash_api_key
from app.db.models import Merchant
from app.db.session import build_session_factory


@pytest.fixture
async def seeded_merchants(
    postgres_container: str,
) -> AsyncGenerator[dict[str, str], None]:
    """Seed active and inactive merchants and return their raw API keys."""
    active_key = "ll_live_secret_active_key_999"
    inactive_key = "ll_live_secret_inactive_key_888"

    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="active-merchant",
                    api_key_hash=hash_api_key(active_key),
                    is_active=True,
                )
            )
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="inactive-merchant",
                    api_key_hash=hash_api_key(inactive_key),
                    is_active=False,
                )
            )
    try:
        yield {"active": active_key, "inactive": inactive_key}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE idempotency_keys, merchants"))
        await engine.dispose()


async def test_missing_and_bad_api_keys_return_401(
    client: AsyncClient,
    seeded_merchants: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify missing, wrong, and inactive API keys return 401 and never log keys."""
    bad_key = "ll_live_totally_wrong_secret_key"
    inactive_key = seeded_merchants["inactive"]

    with caplog.at_level(logging.DEBUG):
        # 1. Missing X-API-Key
        r1 = await client.get(f"/v1/payments/{uuid.uuid4()}")
        assert r1.status_code == 401
        assert r1.json()["error"]["code"] == "UNAUTHORIZED"

        # 2. Wrong X-API-Key
        r2 = await client.get(
            f"/v1/payments/{uuid.uuid4()}", headers={"X-API-Key": bad_key}
        )
        assert r2.status_code == 401
        assert r2.json()["error"]["code"] == "UNAUTHORIZED"

        # 3. Inactive merchant key
        r3 = await client.get(
            f"/v1/payments/{uuid.uuid4()}", headers={"X-API-Key": inactive_key}
        )
        assert r3.status_code == 401
        assert r3.json()["error"]["code"] == "UNAUTHORIZED"

    assert bad_key not in caplog.text
    assert inactive_key not in caplog.text


async def test_valid_api_key_succeeds_and_is_never_logged(
    client: AsyncClient,
    seeded_merchants: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify valid X-API-Key authenticates and raw key never appears in logs."""
    active_key = seeded_merchants["active"]

    with caplog.at_level(logging.DEBUG):
        resp = await client.post(
            "/v1/payments",
            headers={
                "X-API-Key": active_key,
                "Idempotency-Key": "idem-auth-test-1",
            },
            json={
                "source_account_id": str(uuid.uuid4()),
                "destination_account_id": str(uuid.uuid4()),
                "amount": 1500,
                "currency": "INR",
            },
        )
        assert resp.status_code == 201

    assert active_key not in caplog.text
    assert hash_api_key(active_key) not in caplog.text
