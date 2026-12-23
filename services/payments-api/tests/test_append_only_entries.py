import uuid

import asyncpg
import pytest


async def _seed_entry(db_conn: asyncpg.Connection) -> uuid.UUID:
    account_id = uuid.uuid4()
    tx_id = uuid.uuid4()
    entry_id = uuid.uuid4()

    await db_conn.execute(
        """
        INSERT INTO accounts (id, name, account_type, currency)
        VALUES ($1, 'user_wallet:immutable_test', 'LIABILITY', 'INR')
        """,
        account_id,
    )
    await db_conn.execute(
        "INSERT INTO ledger_transactions (id, reference) VALUES ($1, 'immutability')",
        tx_id,
    )
    await db_conn.execute(
        """
        INSERT INTO ledger_entries
            (id, transaction_id, account_id, direction, amount_minor, currency)
        VALUES ($1, $2, $3, 'CREDIT', 2500, 'INR')
        """,
        entry_id,
        tx_id,
        account_id,
    )
    return entry_id


async def test_update_ledger_entry_raises_error(db_conn: asyncpg.Connection) -> None:
    """Verify UPDATE on ledger_entries is blocked by the append-only trigger."""
    entry_id = await _seed_entry(db_conn)

    with pytest.raises(asyncpg.RestrictViolationError, match="append-only"):
        await db_conn.execute(
            "UPDATE ledger_entries SET amount_minor = 9999 WHERE id = $1",
            entry_id,
        )


async def test_delete_ledger_entry_raises_error(db_conn: asyncpg.Connection) -> None:
    """Verify DELETE on ledger_entries is blocked by the append-only trigger."""
    entry_id = await _seed_entry(db_conn)

    with pytest.raises(asyncpg.RestrictViolationError, match="append-only"):
        await db_conn.execute(
            "DELETE FROM ledger_entries WHERE id = $1",
            entry_id,
        )
