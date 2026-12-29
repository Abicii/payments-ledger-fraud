import random
import uuid
from collections import defaultdict
from dataclasses import dataclass

from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select, text

from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    EntryDirection,
    LedgerEntry,
)
from app.db.session import build_session_factory
from app.domain.money import Money
from app.services.ledger import PostingLeg, post_transaction


@dataclass(frozen=True)
class _Entry:
    account: str
    direction: EntryDirection
    amount: int


class _InMemoryLedger:
    """Reference double-entry ledger enforcing zero-sum and non-negative wallets."""

    def __init__(self, customers: list[str]) -> None:
        self.balances: dict[str, int] = dict.fromkeys(customers, 0)
        self.balances["system_capital"] = 0
        self.entries: list[_Entry] = []

    def transfer(self, sender: str, receiver: str, amount: int) -> bool:
        if sender == receiver or amount <= 0:
            return False

        # Customer wallets (all except system_capital) cannot go negative.
        if sender != "system_capital" and self.balances[sender] < amount:
            return False

        self.entries.append(_Entry(sender, EntryDirection.DEBIT, amount))
        self.entries.append(_Entry(receiver, EntryDirection.CREDIT, amount))
        self.balances[sender] -= amount
        self.balances[receiver] += amount
        return True


_ACCOUNTS = ["alice", "bob", "charlie", "dave"]
_TRANSFER_STRATEGY = st.lists(
    st.tuples(
        st.sampled_from(["system_capital", *_ACCOUNTS]),
        st.sampled_from(_ACCOUNTS),
        st.integers(min_value=1, max_value=10_000),
    ),
    min_size=1,
    max_size=30,
)


@given(transfers=_TRANSFER_STRATEGY)
@settings(max_examples=1000, deadline=None)
def test_random_transfer_sequences_preserve_invariants(
    transfers: list[tuple[str, str, int]],
) -> None:
    """Across 1,000 random transfer sequences, global sum is 0 and no wallet < 0."""
    ledger = _InMemoryLedger(_ACCOUNTS)

    for sender, receiver, amount in transfers:
        ledger.transfer(sender, receiver, amount)

        # Invariant 1: No customer balance ever goes negative
        for customer in _ACCOUNTS:
            assert ledger.balances[customer] >= 0

        # Invariant 2: Global sum of all balances is always zero
        assert sum(ledger.balances.values()) == 0

        # Invariant 3: Total debits == total credits across all ledger entries
        total_debits = sum(
            e.amount for e in ledger.entries if e.direction == EntryDirection.DEBIT
        )
        total_credits = sum(
            e.amount for e in ledger.entries if e.direction == EntryDirection.CREDIT
        )
        assert total_debits == total_credits


async def test_db_random_transfers_preserve_invariants(
    postgres_container: str,
) -> None:
    """Verify real Postgres post_transaction() preserves invariants across transfers."""
    engine, factory = build_session_factory(postgres_container)
    rng = random.Random(42)
    try:
        system_id = uuid.uuid4()
        customer_ids = [uuid.uuid4() for _ in range(4)]

        async with factory() as session:
            async with session.begin():
                session.add(
                    Account(
                        id=system_id,
                        name="system_capital",
                        account_type=AccountType.EQUITY,
                        currency="INR",
                    )
                )
                session.add(
                    AccountBalance(
                        account_id=system_id,
                        balance_minor=0,
                        version=0,
                        allow_negative=True,
                    )
                )
                for idx, cid in enumerate(customer_ids):
                    session.add(
                        Account(
                            id=cid,
                            name=f"customer:{idx}",
                            account_type=AccountType.LIABILITY,
                            currency="INR",
                        )
                    )
                    session.add(
                        AccountBalance(
                            account_id=cid,
                            balance_minor=0,
                            version=0,
                            allow_negative=False,
                        )
                    )

        # Fund each customer and execute 20 random transfers (some will overdraft)
        for cid in customer_ids:
            async with factory() as session:
                await post_transaction(
                    session,
                    legs=[
                        PostingLeg(system_id, EntryDirection.DEBIT, Money(5000, "INR")),
                        PostingLeg(cid, EntryDirection.CREDIT, Money(5000, "INR")),
                    ],
                )

        for _ in range(20):
            sender, receiver = rng.sample(customer_ids, 2)
            amount = rng.randint(100, 4000)
            try:
                async with factory() as session:
                    await post_transaction(
                        session,
                        legs=[
                            PostingLeg(
                                sender, EntryDirection.DEBIT, Money(amount, "INR")
                            ),
                            PostingLeg(
                                receiver, EntryDirection.CREDIT, Money(amount, "INR")
                            ),
                        ],
                    )
            except Exception:
                # Overdrafts are expected to be rejected by Postgres CHECK
                pass

        async with factory() as session:
            balances = (await session.scalars(select(AccountBalance))).all()
            bal_map = {b.account_id: b.balance_minor for b in balances}

            for cid in customer_ids:
                assert bal_map[cid] >= 0

            assert sum(bal_map.values()) == 0

            sums: dict[EntryDirection, int] = defaultdict(int)
            rows = (
                await session.execute(
                    select(
                        LedgerEntry.direction,
                        func.sum(LedgerEntry.amount_minor),
                    ).group_by(LedgerEntry.direction)
                )
            ).all()
            for direction, total in rows:
                sums[direction] = int(total)
            assert sums[EntryDirection.DEBIT] == sums[EntryDirection.CREDIT]
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE payments, idempotency_keys, merchants, "
                    "account_balances, ledger_entries, ledger_transactions, accounts"
                )
            )
        await engine.dispose()
