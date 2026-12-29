import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import hash_api_key
from app.db.models import IdempotencyKey, IdempotencyStatus, Merchant
from app.db.session import build_session_factory
from app.services.payments import prune_expired_idempotency_keys


@pytest.fixture
async def retention_factory(
    postgres_container: str,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Provide a session factory and clean idempotency/merchant tables."""
    engine, factory = build_session_factory(postgres_container)
    try:
        yield factory
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("TRUNCATE TABLE payments, idempotency_keys, merchants")
            )
        await engine.dispose()


async def test_prune_deletes_keys_older_than_24_hours_only(
    retention_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify keys older than 24h are deleted while newer keys are preserved."""
    merchant_id = uuid.uuid4()
    now = datetime.now(tz=UTC)

    async with retention_factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=merchant_id,
                    name="retention-merchant",
                    api_key_hash=hash_api_key("ll_test_retention_key"),
                    is_active=True,
                )
            )
            await session.flush()
            session.add(
                IdempotencyKey(
                    merchant_id=merchant_id,
                    key="expired-key-25h",
                    request_hash="hash-old",
                    status=IdempotencyStatus.COMPLETED,
                    response_code=201,
                    response_body={"id": "old"},
                    created_at=now - timedelta(hours=25),
                    updated_at=now - timedelta(hours=25),
                )
            )
            session.add(
                IdempotencyKey(
                    merchant_id=merchant_id,
                    key="fresh-key-1h",
                    request_hash="hash-new",
                    status=IdempotencyStatus.COMPLETED,
                    response_code=201,
                    response_body={"id": "new"},
                    created_at=now - timedelta(hours=1),
                    updated_at=now - timedelta(hours=1),
                )
            )

    async with retention_factory() as session:
        deleted = await prune_expired_idempotency_keys(session, retention_hours=24)
        assert deleted == 1

    async with retention_factory() as session:
        remaining = (
            await session.scalars(select(IdempotencyKey.key))
        ).all()
        assert remaining == ["fresh-key-1h"]
