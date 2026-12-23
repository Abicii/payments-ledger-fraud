from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def to_async_database_url(url: str) -> str:
    """Convert postgresql:// URL to postgresql+asyncpg:// for SQLAlchemy."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def build_session_factory(
    database_url: str | None = None,
) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an AsyncEngine and async_sessionmaker for the given database URL."""
    if database_url is None:
        from app.config import settings

        database_url = settings.database_url

    url = to_async_database_url(database_url)
    engine = create_async_engine(url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, session_factory


_session_factory: async_sessionmaker[AsyncSession] | None = None


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an AsyncSession for FastAPI dependency injection."""
    global _session_factory
    if _session_factory is None:
        _, _session_factory = build_session_factory()

    async with _session_factory() as session:
        yield session
