import uuid
from collections.abc import AsyncGenerator

import asyncpg
import pytest


@pytest.fixture
async def commit_conn(
    postgres_container: str,
) -> AsyncGenerator[asyncpg.Connection, None]:
    """Provide a real committing connection and clean up committed test rows."""
    conn = await asyncpg.connect(postgres_container)
    try:
        yield conn
    finally:
        await conn.execute(
            "TRUNCATE TABLE payments, idempotency_keys, merchants, "
            "account_balances, ledger_entries, ledger_transactions, accounts"
        )
        await conn.close()


async def _seed_two_accounts(
    conn: asyncpg.Connection,
) -> tuple[uuid.UUID, uuid.UUID]:
    alice_id = uuid.uuid4()
    bob_id = uuid.uuid4()
    await conn.execute(
        """
        INSERT INTO accounts (id, name, account_type, currency)
        VALUES
            ($1, 'user_wallet:alice', 'LIABILITY', 'INR'),
            ($2, 'merchant_payable:bob', 'LIABILITY', 'INR')
        """,
        alice_id,
        bob_id,
    )
    return alice_id, bob_id


async def test_balanced_transaction_commits(commit_conn: asyncpg.Connection) -> None:
    """Verify a multi-leg transaction where debits == credits commits cleanly."""
    alice_id, bob_id = await _seed_two_accounts(commit_conn)
    fee_id = uuid.uuid4()
    await commit_conn.execute(
        """
        INSERT INTO accounts (id, name, account_type, currency)
        VALUES ($1, 'platform_fee_revenue', 'REVENUE', 'INR')
        """,
        fee_id,
    )

    tx_id = uuid.uuid4()
    async with commit_conn.transaction():
        await commit_conn.execute(
            "INSERT INTO ledger_transactions (id, reference) VALUES ($1, 'balanced')",
            tx_id,
        )
        await commit_conn.execute(
            """
            INSERT INTO ledger_entries
                (id, transaction_id, account_id, direction, amount_minor, currency)
            VALUES
                ($1, $4, $5, 'DEBIT', 5000, 'INR'),
                ($2, $4, $6, 'CREDIT', 4800, 'INR'),
                ($3, $4, $7, 'CREDIT', 200, 'INR')
            """,
            uuid.uuid4(),
            uuid.uuid4(),
            uuid.uuid4(),
            tx_id,
            alice_id,
            bob_id,
            fee_id,
        )

    count = await commit_conn.fetchval(
        "SELECT COUNT(*) FROM ledger_entries WHERE transaction_id = $1", tx_id
    )
    assert count == 3


async def test_unbalanced_transaction_fails_at_commit(
    commit_conn: asyncpg.Connection,
) -> None:
    """Verify inserts succeed mid-tx, but COMMIT fails when debits != credits."""
    alice_id, bob_id = await _seed_two_accounts(commit_conn)
    tx_id = uuid.uuid4()

    with pytest.raises(asyncpg.CheckViolationError, match="unbalanced"):
        async with commit_conn.transaction():
            await commit_conn.execute(
                "INSERT INTO ledger_transactions (id, reference) VALUES ($1, 'bad')",
                tx_id,
            )
            # Row 1: DEBIT 5000 (temporarily unbalanced — allowed until COMMIT)
            await commit_conn.execute(
                """
                INSERT INTO ledger_entries
                    (id, transaction_id, account_id, direction, amount_minor, currency)
                VALUES ($1, $2, $3, 'DEBIT', 5000, 'INR')
                """,
                uuid.uuid4(),
                tx_id,
                alice_id,
            )
            # Row 2: CREDIT 4000 (still unbalanced: 5000 != 4000)
            await commit_conn.execute(
                """
                INSERT INTO ledger_entries
                    (id, transaction_id, account_id, direction, amount_minor, currency)
                VALUES ($1, $2, $3, 'CREDIT', 4000, 'INR')
                """,
                uuid.uuid4(),
                tx_id,
                bob_id,
            )
        # COMMIT happens here on __aexit__ and must raise CheckViolationError!

    # Confirm the entire transaction was rolled back
    count = await commit_conn.fetchval(
        "SELECT COUNT(*) FROM ledger_transactions WHERE id = $1", tx_id
    )
    assert count == 0


async def test_single_sided_transaction_fails_at_commit(
    commit_conn: asyncpg.Connection,
) -> None:
    """Verify a single DEBIT with no matching CREDIT fails at COMMIT."""
    alice_id, _ = await _seed_two_accounts(commit_conn)
    tx_id = uuid.uuid4()

    with pytest.raises(asyncpg.CheckViolationError, match="unbalanced"):
        async with commit_conn.transaction():
            await commit_conn.execute(
                "INSERT INTO ledger_transactions (id, reference) VALUES ($1, 'single')",
                tx_id,
            )
            await commit_conn.execute(
                """
                INSERT INTO ledger_entries
                    (id, transaction_id, account_id, direction, amount_minor, currency)
                VALUES ($1, $2, $3, 'DEBIT', 5000, 'INR')
                """,
                uuid.uuid4(),
                tx_id,
                alice_id,
            )
