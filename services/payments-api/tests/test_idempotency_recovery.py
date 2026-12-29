import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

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
    Payment,
)
from app.db.session import build_session_factory
from app.schemas.payments import CreatePaymentRequest
from app.services.payments import compute_request_hash


@pytest.fixture
async def recovery_env(
    postgres_container: str,
) -> AsyncGenerator[dict[str, object], None]:
    """Seed a merchant and two funded accounts for crash-recovery tests."""
    raw_key = "ll_test_recovery_key_123"
    merchant_id = uuid.uuid4()
    src_id = uuid.uuid4()
    dst_id = uuid.uuid4()

    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=merchant_id,
                    name="recovery-merchant",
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


async def test_fresh_in_progress_key_within_timeout_returns_409(
    client: AsyncClient, recovery_env: dict[str, object]
) -> None:
    """Verify an IN_PROGRESS key whose locked_at has not expired returns 409."""
    src_id = recovery_env["src_id"]
    dst_id = recovery_env["dst_id"]
    merchant_id = recovery_env["merchant_id"]
    idem_key = "fresh-in-flight-1"

    req = CreatePaymentRequest(
        source_account_id=src_id,  # type: ignore[arg-type]
        destination_account_id=dst_id,  # type: ignore[arg-type]
        amount=2500,
        currency="INR",
    )

    factory = recovery_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        async with session.begin():
            session.add(
                IdempotencyKey(
                    merchant_id=merchant_id,
                    key=idem_key,
                    request_hash=compute_request_hash(req),
                    status=IdempotencyStatus.IN_PROGRESS,
                    locked_at=datetime.now(tz=UTC),
                )
            )

    resp = await client.post(
        "/v1/payments",
        headers={
            **dict(recovery_env["headers"]),  # type: ignore[arg-type]
            "Idempotency-Key": idem_key,
        },
        json={
            "source_account_id": str(src_id),
            "destination_account_id": str(dst_id),
            "amount": 2500,
            "currency": "INR",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "IDEMPOTENCY_IN_PROGRESS"


async def test_stuck_in_progress_key_past_timeout_is_reclaimed_and_succeeds_once(
    client: AsyncClient, recovery_env: dict[str, object]
) -> None:
    """Simulate a mid-request crash leaving IN_PROGRESS past timeout; retry once."""
    src_id = recovery_env["src_id"]
    dst_id = recovery_env["dst_id"]
    merchant_id = recovery_env["merchant_id"]
    idem_key = "crashed-mid-request-1"

    req = CreatePaymentRequest(
        source_account_id=src_id,  # type: ignore[arg-type]
        destination_account_id=dst_id,  # type: ignore[arg-type]
        amount=4000,
        currency="INR",
    )

    # Simulate a crashed worker that claimed IN_PROGRESS 60s ago (> 30s timeout)
    stale_time = datetime.now(tz=UTC) - timedelta(seconds=60)
    factory = recovery_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        async with session.begin():
            session.add(
                IdempotencyKey(
                    merchant_id=merchant_id,
                    key=idem_key,
                    request_hash=compute_request_hash(req),
                    status=IdempotencyStatus.IN_PROGRESS,
                    locked_at=stale_time,
                )
            )

    headers = {
        **dict(recovery_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": idem_key,
    }
    payload = {
        "source_account_id": str(src_id),
        "destination_account_id": str(dst_id),
        "amount": 4000,
        "currency": "INR",
    }

    # First retry reclaims the stale lock and completes the payment
    r1 = await client.post("/v1/payments", headers=headers, json=payload)
    assert r1.status_code == 201
    assert r1.json()["status"] == "COMPLETED"

    # Subsequent retry replays the exact same response without charging twice
    r2 = await client.post("/v1/payments", headers=headers, json=payload)
    assert r2.status_code == 201
    assert r2.json() == r1.json()

    async with factory() as session:  # type: ignore[operator]
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        pay_count = await session.scalar(select(func.count()).select_from(Payment))
        src_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == src_id
            )
        )
        assert tx_count == 1
        assert pay_count == 1
        assert src_bal == 6000
