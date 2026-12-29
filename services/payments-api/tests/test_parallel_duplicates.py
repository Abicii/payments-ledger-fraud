import asyncio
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
async def parallel_env(
    postgres_container: str,
) -> AsyncGenerator[dict[str, object], None]:
    """Seed a merchant and funded accounts for 50-way parallel duplicate test."""
    raw_key = "ll_test_parallel_dup_key_123"
    src_id = uuid.uuid4()
    dst_id = uuid.uuid4()

    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="parallel-merchant",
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
                    balance_minor=100_000,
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


async def test_50_simultaneous_identical_requests_create_one_payment(
    client: AsyncClient,
    parallel_env: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fire 50 identical POST /v1/payments concurrently and assert 1 tx & 1 debit."""
    from app.config import settings

    monkeypatch.setattr(settings, "rate_limit_capacity", 100)
    headers = {
        **dict(parallel_env["headers"]),  # type: ignore[arg-type]
        "Idempotency-Key": "parallel-burst-order-1",
    }
    payload = {
        "source_account_id": str(parallel_env["src_id"]),
        "destination_account_id": str(parallel_env["dst_id"]),
        "amount": 2500,
        "currency": "INR",
        "reference": "parallel-burst",
    }

    responses = await asyncio.gather(
        *[
            client.post("/v1/payments", headers=headers, json=payload)
            for _ in range(50)
        ]
    )

    status_codes = [resp.status_code for resp in responses]
    assert all(code in (201, 409) for code in status_codes)

    success_bodies = [resp.json() for resp in responses if resp.status_code == 201]
    assert len(success_bodies) >= 1
    canonical_body = success_bodies[0]
    assert all(body == canonical_body for body in success_bodies)

    factory = parallel_env["factory"]
    async with factory() as session:  # type: ignore[operator]
        pay_count = await session.scalar(select(func.count()).select_from(Payment))
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        src_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == parallel_env["src_id"]
            )
        )
        dst_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == parallel_env["dst_id"]
            )
        )
        assert pay_count == 1
        assert tx_count == 1
        assert src_bal == 97_500
        assert dst_bal == 2500
