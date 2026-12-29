import os
from collections.abc import AsyncGenerator, Generator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from testcontainers.community.postgres import PostgresContainer

SERVICE_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def postgres_container() -> Generator[str, None, None]:
    """Start a real Postgres container for the test session and run migrations."""
    with PostgresContainer("postgres:16-alpine") as postgres:
        raw_url = postgres.get_connection_url()
        # Normalize SQLAlchemy driver prefix to plain postgresql:// for asyncpg & config
        database_url = raw_url.replace("postgresql+psycopg2://", "postgresql://", 1)

        os.environ["DATABASE_URL"] = database_url
        os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

        alembic_cfg = Config(str(SERVICE_DIR / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(SERVICE_DIR / "alembic"))
        command.upgrade(alembic_cfg, "head")

        yield database_url


@pytest.fixture
async def db_conn(postgres_container: str) -> AsyncGenerator[asyncpg.Connection, None]:
    """Provide a Postgres connection wrapped in a rolled-back transaction per test."""
    conn = await asyncpg.connect(postgres_container)
    tx = conn.transaction()
    await tx.start()
    try:
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


@pytest.fixture
async def client(postgres_container: str) -> AsyncGenerator[AsyncClient, None]:
    """Provide an async HTTP test client wired to the FastAPI app."""
    from app.db.session import build_session_factory, get_session
    from app.main import app

    engine, factory = build_session_factory(postgres_container)

    async def _override_get_session() -> AsyncGenerator:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as async_client:
            yield async_client
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
