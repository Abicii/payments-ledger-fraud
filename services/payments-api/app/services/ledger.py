import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    EntryDirection,
    LedgerEntry,
    LedgerTransaction,
)
from app.domain.money import Money


class LedgerError(Exception):
    """Base error raised by ledger posting operations."""


class UnbalancedTransactionError(LedgerError):
    """Raised when debits do not equal credits."""


class AccountNotFoundError(LedgerError):
    """Raised when a referenced account or balance row does not exist."""


class CurrencyMismatchError(LedgerError):
    """Raised when a posting leg currency does not match the account currency."""


class TransactionNotFoundError(LedgerError):
    """Raised when a referenced transaction does not exist."""


class AlreadyReversedError(LedgerError):
    """Raised when attempting to reverse a transaction more than once."""


@dataclass(frozen=True, slots=True)
class PostingLeg:
    """Single debit or credit leg passed to post_transaction()."""

    account_id: uuid.UUID
    direction: EntryDirection
    money: Money


_CREDIT_NORMAL_TYPES = {
    AccountType.LIABILITY,
    AccountType.EQUITY,
    AccountType.REVENUE,
}


def _signed_balance_delta(
    account_type: AccountType, direction: EntryDirection, amount_minor: int
) -> int:
    """Compute signed balance change based on account normal balance."""
    is_credit_normal = account_type in _CREDIT_NORMAL_TYPES
    if direction == EntryDirection.CREDIT:
        return amount_minor if is_credit_normal else -amount_minor
    return -amount_minor if is_credit_normal else amount_minor


def _validate_legs(legs: Sequence[PostingLeg]) -> None:
    if len(legs) < 2:
        raise UnbalancedTransactionError(
            "A ledger transaction requires at least two legs"
        )

    totals: dict[str, dict[EntryDirection, int]] = defaultdict(
        lambda: {EntryDirection.DEBIT: 0, EntryDirection.CREDIT: 0}
    )
    for leg in legs:
        if leg.money.amount <= 0:
            raise LedgerError("Posting leg amount must be strictly positive")
        totals[leg.money.currency][leg.direction] += leg.money.amount

    for currency, dir_totals in totals.items():
        if dir_totals[EntryDirection.DEBIT] != dir_totals[EntryDirection.CREDIT]:
            raise UnbalancedTransactionError(
                f"Unbalanced posting for {currency}: "
                f"debits={dir_totals[EntryDirection.DEBIT]} != "
                f"credits={dir_totals[EntryDirection.CREDIT]}"
            )


async def _post_transaction_in_tx(
    session: AsyncSession,
    *,
    legs: Sequence[PostingLeg],
    idempotency_key: str | None = None,
    reference: str | None = None,
    reverses_transaction_id: uuid.UUID | None = None,
) -> LedgerTransaction:
    """Execute transaction insert, entry appends, and balance updates in active tx."""
    _validate_legs(legs)

    unique_account_ids = sorted({leg.account_id for leg in legs})

    # Lock accounts and balances in deterministic UUID order to prevent deadlocks.
    stmt = (
        select(Account, AccountBalance)
        .join(AccountBalance, Account.id == AccountBalance.account_id)
        .where(Account.id.in_(unique_account_ids))
        .order_by(Account.id)
        .with_for_update()
    )
    rows = (await session.execute(stmt)).all()
    account_map: dict[uuid.UUID, Account] = {
        account.id: account for account, _ in rows
    }

    for account_id in unique_account_ids:
        if account_id not in account_map:
            raise AccountNotFoundError(
                f"Account or balance row missing for {account_id}"
            )

    tx = LedgerTransaction(
        id=uuid.uuid4(),
        idempotency_key=idempotency_key,
        reference=reference,
        reverses_transaction_id=reverses_transaction_id,
    )
    session.add(tx)
    await session.flush()

    balance_deltas: dict[uuid.UUID, int] = defaultdict(int)
    for leg in legs:
        account = account_map[leg.account_id]
        if account.currency != leg.money.currency:
            raise CurrencyMismatchError(
                f"Account {account.id} currency {account.currency} != "
                f"leg currency {leg.money.currency}"
            )

        session.add(
            LedgerEntry(
                id=uuid.uuid4(),
                transaction_id=tx.id,
                account_id=leg.account_id,
                direction=leg.direction,
                amount_minor=leg.money.amount,
                currency=leg.money.currency,
            )
        )
        balance_deltas[leg.account_id] += _signed_balance_delta(
            account.account_type, leg.direction, leg.money.amount
        )

    await session.flush()

    for account_id in unique_account_ids:
        delta = balance_deltas[account_id]
        if delta == 0:
            continue
        await session.execute(
            update(AccountBalance)
            .where(AccountBalance.account_id == account_id)
            .values(
                balance_minor=AccountBalance.balance_minor + delta,
                version=AccountBalance.version + 1,
            )
        )

    await session.flush()
    return tx


async def post_transaction(
    session: AsyncSession,
    *,
    legs: Sequence[PostingLeg],
    idempotency_key: str | None = None,
    reference: str | None = None,
) -> LedgerTransaction:
    """Insert transaction, entries, and balance updates in one atomic DB transaction."""
    async with session.begin():
        return await _post_transaction_in_tx(
            session,
            legs=legs,
            idempotency_key=idempotency_key,
            reference=reference,
        )


async def reverse(
    session: AsyncSession,
    *,
    transaction_id: uuid.UUID,
    idempotency_key: str | None = None,
    reference: str | None = None,
) -> LedgerTransaction:
    """Create a compensating transaction with opposite entries linked to original."""
    async with session.begin():
        original_tx = await session.scalar(
            select(LedgerTransaction)
            .where(LedgerTransaction.id == transaction_id)
            .with_for_update()
        )
        if original_tx is None:
            raise TransactionNotFoundError(
                f"Transaction {transaction_id} does not exist"
            )

        existing_reversal = await session.scalar(
            select(LedgerTransaction.id).where(
                LedgerTransaction.reverses_transaction_id == transaction_id
            )
        )
        if existing_reversal is not None:
            raise AlreadyReversedError(
                f"Transaction {transaction_id} was already reversed by "
                f"{existing_reversal}"
            )

        original_entries = (
            await session.scalars(
                select(LedgerEntry)
                .where(LedgerEntry.transaction_id == transaction_id)
                .order_by(LedgerEntry.id)
            )
        ).all()

        reversed_legs = [
            PostingLeg(
                account_id=entry.account_id,
                direction=(
                    EntryDirection.CREDIT
                    if entry.direction == EntryDirection.DEBIT
                    else EntryDirection.DEBIT
                ),
                money=Money(amount=entry.amount_minor, currency=entry.currency),
            )
            for entry in original_entries
        ]

        return await _post_transaction_in_tx(
            session,
            legs=reversed_legs,
            idempotency_key=idempotency_key,
            reference=reference or f"reversal:{transaction_id}",
            reverses_transaction_id=transaction_id,
        )
