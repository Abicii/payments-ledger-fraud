"""create payments table

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-29 19:04:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

payment_status_enum = postgresql.ENUM(
    "PENDING",
    "COMPLETED",
    "FAILED",
    "REVERSED",
    name="payment_status",
    create_type=False,
)


def upgrade() -> None:
    op.execute(
        "CREATE TYPE payment_status AS ENUM "
        "('PENDING', 'COMPLETED', 'FAILED', 'REVERSED')"
    )

    op.create_table(
        "payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("merchant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "destination_account_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column(
            "ledger_transaction_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", payment_status_enum, nullable=False),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_minor > 0", name="ck_payments_amount_positive"),
        sa.CheckConstraint(
            "char_length(currency) = 3", name="ck_payments_currency_len"
        ),
        sa.ForeignKeyConstraint(
            ["merchant_id"],
            ["merchants.id"],
            name="fk_payments_merchant_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            ["accounts.id"],
            name="fk_payments_source_account_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["destination_account_id"],
            ["accounts.id"],
            name="fk_payments_destination_account_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_transaction_id"],
            ["ledger_transactions.id"],
            name="fk_payments_ledger_transaction_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "ledger_transaction_id", name="uq_payments_ledger_transaction_id"
        ),
    )


def downgrade() -> None:
    op.drop_table("payments")
    op.execute("DROP TYPE IF EXISTS payment_status")
