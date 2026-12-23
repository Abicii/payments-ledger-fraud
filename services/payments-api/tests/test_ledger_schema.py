import uuid

import asyncpg
import pytest


async def _create_account_and_tx(
    db_conn: asyncpg.Connection,
) -> tuple[uuid.UUID, uuid.UUID]:
    account_id = uuid.uuid4()
    tx_id = uuid.uuid4()

    await db_conn.execute(
        """
        INSERT INTO accounts (id, name, account_type, currency)
        VALUES ($1, $2, 'LIABILITY', 'INR')
        """,
        account_id,
        "user_wallet:test",
    )
    await db_conn.execute(
        """
        INSERT INTO ledger_transactions (id, idempotency_key, reference)
        VALUES ($1, $2, $3)
        """,
        tx_id,
        f"idem-{tx_id}",
        "smoke-ref",
    )
    return account_id, tx_id


async def test_valid_ledger_entry_insert(db_conn: asyncpg.Connection) -> None:
    """Verify valid accounts, transactions, and entries can be inserted."""
    account_id, tx_id = await _create_account_and_tx(db_conn)
    entry_id = uuid.uuid4()

    await db_conn.execute(
        """
        INSERT INTO ledger_entries
            (id, transaction_id, account_id, direction, amount_minor, currency)
        VALUES ($1, $2, $3, 'CREDIT', 5000, 'INR')
        """,
        entry_id,
        tx_id,
        account_id,
    )

    stored_amount = await db_conn.fetchval(
        "SELECT amount_minor FROM ledger_entries WHERE id = $1", entry_id
    )
    assert stored_amount == 5000


@pytest.mark.parametrize("bad_amount", [0, -1, -1000])
async def test_db_rejects_non_positive_amount(
    db_conn: asyncpg.Connection, bad_amount: int
) -> None:
    """Verify CHECK (amount_minor > 0) rejects 0 and negative inserts in Postgres."""
    account_id, tx_id = await _create_account_and_tx(db_conn)

    with pytest.raises(asyncpg.CheckViolationError):
        await db_conn.execute(
            """
            INSERT INTO ledger_entries
                (id, transaction_id, account_id, direction, amount_minor, currency)
            VALUES ($1, $2, $3, 'DEBIT', $4, 'INR')
            """,
            uuid.uuid4(),
            tx_id,
            account_id,
            bad_amount,
        )


async def test_db_rejects_invalid_direction_enum(db_conn: asyncpg.Connection) -> None:
    """Verify entry_direction enum in Postgres rejects invalid values."""
    account_id, tx_id = await _create_account_and_tx(db_conn)

    with pytest.raises(asyncpg.InvalidTextRepresentationError):
        await db_conn.execute(
            """
            INSERT INTO ledger_entries
                (id, transaction_id, account_id, direction, amount_minor, currency)
            VALUES ($1, $2, $3, 'SIDEWAYS', 100, 'INR')
            """,
            uuid.uuid4(),
            tx_id,
            account_id,
        )


async def test_db_rejects_missing_account_fk(db_conn: asyncpg.Connection) -> None:
    """Verify foreign key rejects entries referencing a non-existent account."""
    _, tx_id = await _create_account_and_tx(db_conn)

    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await db_conn.execute(
            """
            INSERT INTO ledger_entries
                (id, transaction_id, account_id, direction, amount_minor, currency)
            VALUES ($1, $2, $3, 'DEBIT', 100, 'INR')
            """,
            uuid.uuid4(),
            tx_id,
            uuid.uuid4(),
        )


async def test_db_rejects_missing_transaction_fk(db_conn: asyncpg.Connection) -> None:
    """Verify foreign key rejects entries referencing a non-existent transaction."""
    account_id, _ = await _create_account_and_tx(db_conn)

    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await db_conn.execute(
            """
            INSERT INTO ledger_entries
                (id, transaction_id, account_id, direction, amount_minor, currency)
            VALUES ($1, $2, $3, 'DEBIT', 100, 'INR')
            """,
            uuid.uuid4(),
            uuid.uuid4(),
            account_id,
        )


async def test_account_id_created_at_index_exists(db_conn: asyncpg.Connection) -> None:
    """Verify composite index on (account_id, created_at) exists in pg_indexes."""
    indexdef = await db_conn.fetchval(
        """
        SELECT indexdef
        FROM pg_indexes
        WHERE tablename = 'ledger_entries'
          AND indexname = 'ix_ledger_entries_account_id_created_at'
        """
    )
    assert indexdef is not None
    assert "(account_id, created_at)" in indexdef
