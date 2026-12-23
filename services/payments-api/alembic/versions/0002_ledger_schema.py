"""create accounts, ledger_transactions, and ledger_entries

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23 18:20:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

account_type_enum = postgresql.ENUM(
    "ASSET",
    "LIABILITY",
    "EQUITY",
    "REVENUE",
    "EXPENSE",
    name="account_type",
    create_type=False,
)
entry_direction_enum = postgresql.ENUM(
    "DEBIT",
    "CREDIT",
    name="entry_direction",
    create_type=False,
)


def upgrade() -> None:
    op.execute(
        "CREATE TYPE account_type AS ENUM "
        "('ASSET', 'LIABILITY', 'EQUITY', 'REVENUE', 'EXPENSE')"
    )
    op.execute("CREATE TYPE entry_direction AS ENUM ('DEBIT', 'CREDIT')")

    op.create_table(
        "accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("account_type", account_type_enum, nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3", name="ck_accounts_currency_len"
        ),
    )

    op.create_table(
        "ledger_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_ledger_transactions_idempotency_key"
        ),
    )

    op.create_table(
        "ledger_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("direction", entry_direction_enum, nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "amount_minor > 0", name="ck_ledger_entries_amount_positive"
        ),
        sa.CheckConstraint(
            "char_length(currency) = 3", name="ck_ledger_entries_currency_len"
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["ledger_transactions.id"],
            name="fk_ledger_entries_transaction_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_ledger_entries_account_id",
            ondelete="RESTRICT",
        ),
    )

    op.create_index(
        "ix_ledger_entries_account_id_created_at",
        "ledger_entries",
        ["account_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ledger_entries_account_id_created_at", table_name="ledger_entries"
    )
    op.drop_table("ledger_entries")
    op.drop_table("ledger_transactions")
    op.drop_table("accounts")
    op.execute("DROP TYPE IF EXISTS entry_direction")
    op.execute("DROP TYPE IF EXISTS account_type")
