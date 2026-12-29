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
    IdempotencyKey,
    IdempotencyStatus,
    LedgerTransaction,
    Merchant,
)
from app.db.session import build_session_factory
from app.schemas.payments import CreatePaymentRequest
from app.services.payments import compute_request_hash


@pytest.fixture
async def conflict_env(
    postgres_container: str,
) -> AsyncGenerator[dict[str, object], None]:
    """Seed a merchant and two funded accounts for idempotency conflict tests."""
    raw_key = "ll_test_idem_conflict_key_123"
    merchant_id = uuid.uuid4()
    src_id = uuid.uuid4()
    dst_id = uuid.uuid4()

    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=merchant_id,
                    name="conflict-merchant",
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
            "merchant_id": merchant_id,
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


async def test_duplicate_in_flight_key_returns_409(
    client: AsyncClient, conflict_env: dict[str, object]
) -> None:
    """Verify reusing an IN_PROGRESS Idempotency-Key returns 409 Conflict."""
    src_id = conflict_env["src_id"]
    dst_id = conflict_env["dst_id"]
    merchant_id = conflict_env["merchant_id"]
    idem_key = "in-flight-order-1"

    req = CreatePaymentRequest(
        source_account_id=src_id,  # type: ignore[arg-type]
        destination_account_id=dst_id,  # type: ignore[arg-type]
        amount=2000,
        currency="INR",
    )

    factory = conflict_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        async with session.begin():
            session.add(
                IdempotencyKey(
                    merchant_id=merchant_id,
                    key=idem_key,
                    request_hash=compute_request_hash(req),
                    status=IdempotencyStatus.IN_PROGRESS,
                )
            )

    headers = {
        **dict(conflict_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": idem_key,
    }
    resp = await client.post(
        "/v1/payments",
        headers=headers,
        json={
            "source_account_id": str(src_id),
            "destination_account_id": str(dst_id),
            "amount": 2000,
            "currency": "INR",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "IDEMPOTENCY_IN_PROGRESS"


async def test_same_key_with_different_payload_returns_422(
    client: AsyncClient, conflict_env: dict[str, object]
) -> None:
    """Verify reusing an Idempotency-Key with a different payload returns 422."""
    src_id = conflict_env["src_id"]
    dst_id = conflict_env["dst_id"]
    headers = {
        **dict(conflict_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": "reuse-mismatch-order-1",
    }

    r1 = await client.post(
        "/v1/payments",
        headers=headers,
        json={
            "source_account_id": str(src_id),
            "destination_account_id": str(dst_id),
            "amount": 2000,
            "currency": "INR",
        },
    )
    assert r1.status_code == 201

    # Same Idempotency-Key, different amount -> 422
    r2 = await client.post(
        "/v1/payments",
        headers=headers,
        json={
            "source_account_id": str(src_id),
            "destination_account_id": str(dst_id),
            "amount": 3000,
            "currency": "INR",
        },
    )
    assert r2.status_code == 422
    assert r2.json()["error"]["code"] == "IDEMPOTENCY_PAYLOAD_MISMATCH"

    # Original payment remains intact with only 1 transaction and 2000 debited
    factory = conflict_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        src_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == src_id
            )
        )
        assert tx_count == 1
        assert src_bal == 8000
