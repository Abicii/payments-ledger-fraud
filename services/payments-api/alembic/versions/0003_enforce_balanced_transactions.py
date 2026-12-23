"""enforce balanced transactions with deferred constraint trigger

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-23 18:28:00

"""
from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION check_ledger_transaction_balanced()
        RETURNS TRIGGER AS $$
        DECLARE
            v_tx_id UUID;
            v_unbalanced_currency TEXT;
        BEGIN
            v_tx_id := COALESCE(NEW.transaction_id, OLD.transaction_id);

            SELECT currency
            INTO v_unbalanced_currency
            FROM ledger_entries
            WHERE transaction_id = v_tx_id
            GROUP BY currency
            HAVING COALESCE(
                SUM(CASE WHEN direction = 'DEBIT' THEN amount_minor ELSE 0 END), 0
            ) <> COALESCE(
                SUM(CASE WHEN direction = 'CREDIT' THEN amount_minor ELSE 0 END), 0
            )
            LIMIT 1;

            IF FOUND THEN
                RAISE EXCEPTION
                    'Ledger transaction % is unbalanced for currency %: '
                    'debits must equal credits',
                    v_tx_id, v_unbalanced_currency
                    USING ERRCODE = 'check_violation';
            END IF;

            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_ledger_entries_balanced
        AFTER INSERT OR UPDATE OR DELETE ON ledger_entries
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION check_ledger_transaction_balanced();
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_ledger_entries_balanced ON ledger_entries"
    )
    op.execute("DROP FUNCTION IF EXISTS check_ledger_transaction_balanced()")
