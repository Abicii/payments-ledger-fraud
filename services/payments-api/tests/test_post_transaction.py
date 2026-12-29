import uuid
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    EntryDirection,
    LedgerEntry,
    LedgerTransaction,
)
from app.db.session import build_session_factory
from app.domain.money import Money
from app.services.ledger import (
    AccountNotFoundError,
    PostingLeg,
    UnbalancedTransactionError,
    post_transaction,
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
    currency: str = "INR",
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
                    currency=currency,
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


async def test_post_transaction_happy_path(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify funding and multi-leg payment update entries and balances atomically."""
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

    # 1. Fund Alice with 10,000 paise
    async with session_factory() as session:
        await post_transaction(
            session,
            idempotency_key="fund-alice-1",
            reference="deposit",
            legs=[
                PostingLeg(system_id, EntryDirection.DEBIT, Money(10000, "INR")),
                PostingLeg(alice_id, EntryDirection.CREDIT, Money(10000, "INR")),
            ],
        )

    # 2. Alice pays Bob 4,800 + platform fee 200
    async with session_factory() as session:
        await post_transaction(
            session,
            idempotency_key="pay-bob-1",
            reference="order-1",
            legs=[
                PostingLeg(alice_id, EntryDirection.DEBIT, Money(5000, "INR")),
                PostingLeg(bob_id, EntryDirection.CREDIT, Money(4800, "INR")),
                PostingLeg(fee_id, EntryDirection.CREDIT, Money(200, "INR")),
            ],
        )

    async with session_factory() as session:
        balances = {
            row.account_id: (row.balance_minor, row.version)
            for row in (await session.scalars(select(AccountBalance))).all()
        }
        assert balances[alice_id] == (5000, 2)
        assert balances[bob_id] == (4800, 1)
        assert balances[fee_id] == (200, 1)
        assert balances[system_id] == (-10000, 1)


async def test_overdraft_failure_leaves_no_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify failure on balance update rolls back transaction and entries."""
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

    # Fund Alice with 5,000 paise
    async with session_factory() as session:
        await post_transaction(
            session,
            idempotency_key="fund-alice-2",
            legs=[
                PostingLeg(system_id, EntryDirection.DEBIT, Money(5000, "INR")),
                PostingLeg(alice_id, EntryDirection.CREDIT, Money(5000, "INR")),
            ],
        )

    # Attempt to spend 6,000 paise -> balance_minor >= 0 CHECK fails at step 3
    with pytest.raises(IntegrityError):
        async with session_factory() as session:
            await post_transaction(
                session,
                idempotency_key="overdraft-attempt",
                legs=[
                    PostingLeg(alice_id, EntryDirection.DEBIT, Money(6000, "INR")),
                    PostingLeg(bob_id, EntryDirection.CREDIT, Money(6000, "INR")),
                ],
            )

    # Verify zero orphan transactions/entries and unchanged balances
    async with session_factory() as session:
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        entry_count = await session.scalar(
            select(func.count()).select_from(LedgerEntry)
        )
        alice_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == alice_id
            )
        )
        bob_bal = await session.scalar(
            select(AccountBalance.balance_minor).where(
                AccountBalance.account_id == bob_id
            )
        )
        assert tx_count == 1
        assert entry_count == 2
        assert alice_bal == 5000
        assert bob_bal == 0


async def test_unbalanced_and_missing_account_leave_no_rows(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify validation/account failures leave zero rows in the DB."""
    alice_id = await _seed_account(
        session_factory, name="user_wallet:alice", account_type=AccountType.LIABILITY
    )

    with pytest.raises(UnbalancedTransactionError):
        async with session_factory() as session:
            await post_transaction(
                session,
                legs=[
                    PostingLeg(alice_id, EntryDirection.DEBIT, Money(500, "INR")),
                    PostingLeg(uuid.uuid4(), EntryDirection.CREDIT, Money(400, "INR")),
                ],
            )

    with pytest.raises(AccountNotFoundError):
        async with session_factory() as session:
            await post_transaction(
                session,
                legs=[
                    PostingLeg(alice_id, EntryDirection.DEBIT, Money(500, "INR")),
                    PostingLeg(uuid.uuid4(), EntryDirection.CREDIT, Money(500, "INR")),
                ],
            )

    async with session_factory() as session:
        tx_count = await session.scalar(
            select(func.count()).select_from(LedgerTransaction)
        )
        entry_count = await session.scalar(
            select(func.count()).select_from(LedgerEntry)
        )
        assert tx_count == 0
        assert entry_count == 0
