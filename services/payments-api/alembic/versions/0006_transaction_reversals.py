"""add reverses_transaction_id for compensating reversals

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-23 19:35:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ledger_transactions",
        sa.Column(
            "reverses_transaction_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_ledger_transactions_reverses_id",
        "ledger_transactions",
        "ledger_transactions",
        ["reverses_transaction_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_ledger_transactions_reverses_id",
        "ledger_transactions",
        ["reverses_transaction_id"],
    )
    op.create_check_constraint(
        "ck_ledger_transactions_no_self_reverse",
        "ledger_transactions",
        "reverses_transaction_id <> id",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_ledger_transactions_no_self_reverse",
        "ledger_transactions",
        type_="check",
    )
    op.drop_constraint(
        "uq_ledger_transactions_reverses_id",
        "ledger_transactions",
        type_="unique",
    )
    op.drop_constraint(
        "fk_ledger_transactions_reverses_id",
        "ledger_transactions",
        type_="foreignkey",
    )
    op.drop_column("ledger_transactions", "reverses_transaction_id")
