import logging
import uuid
from collections.abc import AsyncGenerator

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import hash_api_key
from app.db.models import Account, AccountBalance, AccountType, Merchant
from app.db.session import build_session_factory


@pytest.fixture
async def seeded_auth_env(
    postgres_container: str,
) -> AsyncGenerator[dict[str, object], None]:
    """Seed active/inactive merchants and funded accounts for auth tests."""
    active_key = "ll_live_secret_active_key_999"
    inactive_key = "ll_live_secret_inactive_key_888"
    src_id = uuid.uuid4()
    dst_id = uuid.uuid4()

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
            session.add(
                Account(
                    id=src_id,
                    name="auth-src",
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
                    name="auth-dst",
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
    try:
        yield {
            "active": active_key,
            "inactive": inactive_key,
            "src_id": str(src_id),
            "dst_id": str(dst_id),
        }
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE payments, idempotency_keys, merchants, "
                    "account_balances, ledger_entries, ledger_transactions, accounts"
                )
            )
        await engine.dispose()


async def test_missing_and_bad_api_keys_return_401(
    client: AsyncClient,
    seeded_auth_env: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify missing, wrong, and inactive API keys return 401 and never log keys."""
    bad_key = "ll_live_totally_wrong_secret_key"
    inactive_key = str(seeded_auth_env["inactive"])

    with caplog.at_level(logging.DEBUG):
        r1 = await client.get(f"/v1/payments/{uuid.uuid4()}")
        assert r1.status_code == 401
        assert r1.json()["error"]["code"] == "UNAUTHORIZED"

        r2 = await client.get(
            f"/v1/payments/{uuid.uuid4()}", headers={"X-API-Key": bad_key}
        )
        assert r2.status_code == 401
        assert r2.json()["error"]["code"] == "UNAUTHORIZED"

        r3 = await client.get(
            f"/v1/payments/{uuid.uuid4()}", headers={"X-API-Key": inactive_key}
        )
        assert r3.status_code == 401
        assert r3.json()["error"]["code"] == "UNAUTHORIZED"

    assert bad_key not in caplog.text
    assert inactive_key not in caplog.text


async def test_valid_api_key_succeeds_and_is_never_logged(
    client: AsyncClient,
    seeded_auth_env: dict[str, object],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify valid X-API-Key authenticates and raw key never appears in logs."""
    active_key = str(seeded_auth_env["active"])

    with caplog.at_level(logging.DEBUG):
        resp = await client.post(
            "/v1/payments",
            headers={
                "X-API-Key": active_key,
                "Idempotency-Key": "idem-auth-test-1",
            },
            json={
                "source_account_id": seeded_auth_env["src_id"],
                "destination_account_id": seeded_auth_env["dst_id"],
                "amount": 1500,
                "currency": "INR",
            },
        )
        assert resp.status_code == 201

    assert active_key not in caplog.text
    assert hash_api_key(active_key) not in caplog.text
