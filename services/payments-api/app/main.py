import logging

import asyncpg
import redis.asyncio as aioredis
from fastapi import FastAPI, status
from fastapi.responses import JSONResponse

from app.config import settings
from app.logging import configure_logging
from app.middleware import RequestContextMiddleware

configure_logging(settings.log_level)
logger = logging.getLogger("app.main")

app = FastAPI(title=settings.app_name, version="0.1.0")
app.add_middleware(RequestContextMiddleware)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Liveness probe: confirms the API process is running."""
    return {"status": "ok"}


@app.get("/ready")
async def readiness_check() -> JSONResponse:
    """Readiness probe: verifies Postgres and Redis connectivity."""
    checks: dict[str, str] = {}

    # Check Postgres
    try:
        conn = await asyncpg.connect(settings.database_url, timeout=2.0)
        try:
            await conn.fetchval("SELECT 1")
            checks["database"] = "ok"
        finally:
            await conn.close()
    except Exception as exc:
        logger.warning("Database readiness check failed", extra={"error": str(exc)})
        checks["database"] = "error"

    # Check Redis
    try:
        client = aioredis.from_url(settings.redis_url, socket_timeout=2.0)
        try:
            await client.ping()
            checks["redis"] = "ok"
        finally:
            await client.aclose()
    except Exception as exc:
        logger.warning("Redis readiness check failed", extra={"error": str(exc)})
        checks["redis"] = "error"

    all_ok = all(value == "ok" for value in checks.values())
    status_code = status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE
    payload = {"status": "ready" if all_ok else "not_ready", "checks": checks}

    logger.info("Readiness check finished", extra={"ready": all_ok, "checks": checks})
    return JSONResponse(status_code=status_code, content=payload)
