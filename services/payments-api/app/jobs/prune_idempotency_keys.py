import asyncio
import logging

from app.config import settings
from app.db.session import build_session_factory
from app.logging import configure_logging
from app.services.payments import prune_expired_idempotency_keys

logger = logging.getLogger("app.jobs.prune_idempotency_keys")


async def run_prune() -> int:
    """Prune idempotency keys older than configured retention_hours."""
    engine, factory = build_session_factory()
    try:
        async with factory() as session:
            deleted = await prune_expired_idempotency_keys(
                session, retention_hours=settings.idempotency_retention_hours
            )
            logger.info(
                "Pruned expired idempotency keys",
                extra={
                    "deleted_count": deleted,
                    "retention_hours": settings.idempotency_retention_hours,
                },
            )
            return deleted
    finally:
        await engine.dispose()


if __name__ == "__main__":
    configure_logging(settings.log_level)
    asyncio.run(run_prune())
