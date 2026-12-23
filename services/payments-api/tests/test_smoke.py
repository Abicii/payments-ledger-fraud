import asyncpg
from httpx import AsyncClient


async def test_postgres_container_and_migrations(db_conn: asyncpg.Connection) -> None:
    """Verify real Postgres container is running and Alembic baseline is applied."""
    result = await db_conn.fetchval("SELECT 1")
    assert result == 1

    version = await db_conn.fetchval("SELECT version_num FROM alembic_version")
    assert version == "0006"


async def test_per_test_isolation_part_one(db_conn: asyncpg.Connection) -> None:
    """Create a temporary table/row that should be rolled back after this test."""
    await db_conn.execute("CREATE TABLE _smoke_isolation (val INT)")
    await db_conn.execute("INSERT INTO _smoke_isolation VALUES (123)")
    assert await db_conn.fetchval("SELECT val FROM _smoke_isolation") == 123


async def test_per_test_isolation_part_two(db_conn: asyncpg.Connection) -> None:
    """Confirm the table from part_one does not leak into this test."""
    exists = await db_conn.fetchval(
        "SELECT to_regclass('public._smoke_isolation')"
    )
    assert exists is None


async def test_health_endpoint(client: AsyncClient) -> None:
    """Verify FastAPI /health liveness endpoint and X-Request-ID header."""
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "x-request-id" in response.headers
