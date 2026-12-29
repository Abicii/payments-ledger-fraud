import uuid
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    EntryDirection,
    LedgerEntry,
)
from app.db.session import build_session_factory
from app.domain.money import Money
from app.services.ledger import (
    AlreadyReversedError,
    PostingLeg,
    TransactionNotFoundError,
    post_transaction,
    reverse,
)


@pytest.fixture
async def session_factory(
    postgres_container: str,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Provide an AsyncSession factory and clean all tables after each test."""
    engine, factory = build_session_factory(postgres_container)
    try:
        yield factory
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE payments, idempotency_keys, merchants, "
                    "account_balances, ledger_entries, ledger_transactions, accounts"
                )
            )
        await engine.dispose()


async def _seed_account(
    factory: async_sessionmaker[AsyncSession],
    *,
    name: str,
    account_type: AccountType,
    allow_negative: bool = False,
) -> uuid.UUID:
    account_id = uuid.uuid4()
    async with factory() as session:
        async with session.begin():
            session.add(
                Account(
                    id=account_id,
                    name=name,
                    account_type=account_type,
                    currency="INR",
                )
            )
            session.add(
                AccountBalance(
                    account_id=account_id,
                    balance_minor=0,
                    version=0,
                    allow_negative=allow_negative,
                )
            )
    return account_id


async def test_reverse_restores_balances_and_keeps_originals_untouched(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify reverse() appends opposite entries and restores all balances."""
    system_id = await _seed_account(
        session_factory,
        name="system_capital",
        account_type=AccountType.EQUITY,
        allow_negative=True,
    )
    alice_id = await _seed_account(
        session_factory, name="user_wallet:alice", account_type=AccountType.LIABILITY
    )
    bob_id = await _seed_account(
        session_factory, name="merchant_payable:bob", account_type=AccountType.LIABILITY
    )
    fee_id = await _seed_account(
        session_factory, name="platform_fee_revenue", account_type=AccountType.REVENUE
    )

    # Fund Alice with 10,000
    async with session_factory() as session:
        await post_transaction(
            session,
            idempotency_key="fund-1",
            legs=[
                PostingLeg(system_id, EntryDirection.DEBIT, Money(10000, "INR")),
                PostingLeg(alice_id, EntryDirection.CREDIT, Money(10000, "INR")),
            ],
        )

    # Alice pays Bob 4,800 + fee 200
    async with session_factory() as session:
        payment_tx = await post_transaction(
            session,
            idempotency_key="pay-1",
            reference="order-100",
            legs=[
                PostingLeg(alice_id, EntryDirection.DEBIT, Money(5000, "INR")),
                PostingLeg(bob_id, EntryDirection.CREDIT, Money(4800, "INR")),
                PostingLeg(fee_id, EntryDirection.CREDIT, Money(200, "INR")),
            ],
        )

    # Reverse the payment
    async with session_factory() as session:
        reversal_tx = await reverse(
            session, transaction_id=payment_tx.id, idempotency_key="rev-pay-1"
        )

    assert reversal_tx.reverses_transaction_id == payment_tx.id

    async with session_factory() as session:
        # Original entries must remain untouched
        orig_entries = (
            await session.scalars(
                select(LedgerEntry).where(LedgerEntry.transaction_id == payment_tx.id)
            )
        ).all()
        assert len(orig_entries) == 3

        # Reversal entries must have opposite directions
        rev_entries = (
            await session.scalars(
                select(LedgerEntry).where(LedgerEntry.transaction_id == reversal_tx.id)
            )
        ).all()
        assert len(rev_entries) == 3
        rev_by_account = {e.account_id: e for e in rev_entries}
        assert rev_by_account[alice_id].direction == EntryDirection.CREDIT
        assert rev_by_account[alice_id].amount_minor == 5000
        assert rev_by_account[bob_id].direction == EntryDirection.DEBIT
        assert rev_by_account[bob_id].amount_minor == 4800
        assert rev_by_account[fee_id].direction == EntryDirection.DEBIT
        assert rev_by_account[fee_id].amount_minor == 200

        # All balances must be restored to pre-payment state
        bal_map = {
            row.account_id: row.balance_minor
            for row in (await session.scalars(select(AccountBalance))).all()
        }
        assert bal_map[alice_id] == 10000
        assert bal_map[bob_id] == 0
        assert bal_map[fee_id] == 0
        assert bal_map[system_id] == -10000


async def test_cannot_reverse_twice_or_missing_tx(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify double-reversal and missing transaction IDs are rejected."""
    system_id = await _seed_account(
        session_factory,
        name="system_capital",
        account_type=AccountType.EQUITY,
        allow_negative=True,
    )
    alice_id = await _seed_account(
        session_factory, name="user_wallet:alice", account_type=AccountType.LIABILITY
    )

    async with session_factory() as session:
        tx = await post_transaction(
            session,
            legs=[
                PostingLeg(system_id, EntryDirection.DEBIT, Money(2000, "INR")),
                PostingLeg(alice_id, EntryDirection.CREDIT, Money(2000, "INR")),
            ],
        )

    async with session_factory() as session:
        await reverse(session, transaction_id=tx.id)

    with pytest.raises(AlreadyReversedError):
        async with session_factory() as session:
            await reverse(session, transaction_id=tx.id)

    with pytest.raises(TransactionNotFoundError):
        async with session_factory() as session:
            await reverse(session, transaction_id=uuid.uuid4())
