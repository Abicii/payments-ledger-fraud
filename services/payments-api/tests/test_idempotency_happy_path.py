import uuid
from collections.abc import AsyncGenerator

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text

from app.core.security import hash_api_key
from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    LedgerTransaction,
    Merchant,
    Payment,
)
from app.db.session import build_session_factory


@pytest.fixture
async def payment_env(
    postgres_container: str,
) -> AsyncGenerator[dict[str, object], None]:
    """Seed merchant and two funded accounts for idempotency tests."""
    raw_key = "ll_test_idem_happy_key_123"
    src_id = uuid.uuid4()
    dst_id = uuid.uuid4()

    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="idem-merchant",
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
    try:
        yield {
            "headers": {"X-API-Key": raw_key},
            "src_id": src_id,
            "dst_id": dst_id,
            "factory": factory,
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


async def test_same_idempotency_key_twice_returns_identical_response_and_one_tx(
    client: AsyncClient, payment_env: dict[str, object]
) -> None:
    """Verify retrying with the same key replays the 201 response with 1 ledger tx."""
    headers = {
        **dict(payment_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": "checkout-order-555",
    }
    payload = {
        "source_account_id": str(payment_env["src_id"]),
        "destination_account_id": str(payment_env["dst_id"]),
        "amount": 3500,
        "currency": "INR",
        "reference": "order-555",
    }

    r1 = await client.post("/v1/payments", headers=headers, json=payload)
    r2 = await client.post("/v1/payments", headers=headers, json=payload)

    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json() == r2.json()
    assert r1.json()["status"] == "COMPLETED"

    # GET /v1/payments/{id} returns the persisted payment
    payment_id = r1.json()["id"]
    get_resp = await client.get(
        f"/v1/payments/{payment_id}",
        headers=dict(payment_env["headers"]),  # type: ignore[arg-type]
    )
    assert get_resp.status_code == 200
    assert get_resp.json() == r1.json()

    # Verify DB has exactly 1 payment, 1 ledger_transaction, and 1 debit
    factory = payment_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        pay_count = await session.scalar(select(func.count()).select_from(Payment))
        src_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == payment_env["src_id"]
            )
        )
        dst_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == payment_env["dst_id"]
            )
        )
        assert tx_count == 1
        assert pay_count == 1
        assert src_bal == 6500
        assert dst_bal == 3500
