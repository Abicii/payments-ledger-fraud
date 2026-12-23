import uuid

import asyncpg
import pytest


async def _create_account_with_balance(
    db_conn: asyncpg.Connection,
    *,
    initial_balance: int = 0,
    allow_negative: bool = False,
) -> uuid.UUID:
    account_id = uuid.uuid4()
    await db_conn.execute(
        """
        INSERT INTO accounts (id, name, account_type, currency)
        VALUES ($1, $2, 'LIABILITY', 'INR')
        """,
        account_id,
        f"wallet:{account_id}",
    )
    await db_conn.execute(
        """
        INSERT INTO account_balances
            (account_id, balance_minor, version, allow_negative)
        VALUES ($1, $2, 0, $3)
        """,
        account_id,
        initial_balance,
        allow_negative,
    )
    return account_id


async def test_customer_account_blocks_overdraft(db_conn: asyncpg.Connection) -> None:
    """Verify Postgres rejects negative balance_minor on customer accounts."""
    account_id = await _create_account_with_balance(
        db_conn, initial_balance=500, allow_negative=False
    )

    # Spending exact balance down to 0 is allowed
    await db_conn.execute(
        """
        UPDATE account_balances
        SET balance_minor = balance_minor - 500, version = version + 1
        WHERE account_id = $1
        """,
        account_id,
    )
    assert (
        await db_conn.fetchval(
            "SELECT balance_minor FROM account_balances WHERE account_id = $1",
            account_id,
        )
        == 0
    )

    # Overdraft below 0 must be rejected by Postgres itself
    with pytest.raises(asyncpg.CheckViolationError):
        await db_conn.execute(
            """
            UPDATE account_balances
            SET balance_minor = balance_minor - 1, version = version + 1
            WHERE account_id = $1
            """,
            account_id,
        )


async def test_system_account_allows_negative_when_configured(
    db_conn: asyncpg.Connection,
) -> None:
    """Verify system/contra accounts with allow_negative=True can go negative."""
    account_id = await _create_account_with_balance(
        db_conn, initial_balance=0, allow_negative=True
    )

    await db_conn.execute(
        """
        UPDATE account_balances
        SET balance_minor = balance_minor - 10000, version = version + 1
        WHERE account_id = $1
        """,
        account_id,
    )
    balance = await db_conn.fetchval(
        "SELECT balance_minor FROM account_balances WHERE account_id = $1",
        account_id,
    )
    assert balance == -10000


async def test_optimistic_locking_with_version(db_conn: asyncpg.Connection) -> None:
    """Verify stale version updates 0 rows while current version succeeds."""
    account_id = await _create_account_with_balance(
        db_conn, initial_balance=1000, allow_negative=False
    )

    # First writer reads version=0 and updates to version=1
    status_ok = await db_conn.execute(
        """
        UPDATE account_balances
        SET balance_minor = balance_minor - 300, version = version + 1
        WHERE account_id = $1 AND version = 0
        """,
        account_id,
    )
    assert status_ok == "UPDATE 1"

    # Second concurrent writer still holding stale version=0 updates 0 rows
    status_stale = await db_conn.execute(
        """
        UPDATE account_balances
        SET balance_minor = balance_minor - 300, version = version + 1
        WHERE account_id = $1 AND version = 0
        """,
        account_id,
    )
    assert status_stale == "UPDATE 0"
