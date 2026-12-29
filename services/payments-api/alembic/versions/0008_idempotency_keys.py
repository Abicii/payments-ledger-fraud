"""create idempotency_keys table

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-29 19:01:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

idempotency_status_enum = postgresql.ENUM(
    "IN_PROGRESS",
    "COMPLETED",
    "FAILED",
    name="idempotency_status",
    create_type=False,
)


def upgrade() -> None:
    op.execute(
        "CREATE TYPE idempotency_status AS ENUM "
        "('IN_PROGRESS', 'COMPLETED', 'FAILED')"
    )

    op.create_table(
        "idempotency_keys",
        sa.Column("merchant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("status", idempotency_status_enum, nullable=False),
        sa.Column("response_code", sa.Integer(), nullable=True),
        sa.Column("response_body", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["merchant_id"],
            ["merchants.id"],
            name="fk_idempotency_keys_merchant_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("merchant_id", "key", name="pk_idempotency_keys"),
    )


def downgrade() -> None:
    op.drop_table("idempotency_keys")
    op.execute("DROP TYPE IF EXISTS idempotency_status")
