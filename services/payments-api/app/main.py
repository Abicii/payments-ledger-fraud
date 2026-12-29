import logging

import asyncpg
import redis.asyncio as aioredis
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.v1.payments import router as payments_router
from app.config import settings
from app.core.exceptions import APIError
from app.logging import configure_logging, request_id_ctx
from app.middleware import RequestContextMiddleware
from app.schemas.errors import ErrorDetail, ErrorResponse

configure_logging(settings.log_level)
logger = logging.getLogger("app.main")

app = FastAPI(title=settings.app_name, version="0.1.0")
app.add_middleware(RequestContextMiddleware)
app.include_router(payments_router)


@app.exception_handler(APIError)
async def api_error_handler(_request: Request, exc: APIError) -> JSONResponse:
    """Serialize domain/API errors into the standard ErrorResponse envelope."""
    envelope = ErrorResponse(
        error=ErrorDetail(
            code=exc.code,
            message=exc.message,
            request_id=request_id_ctx.get(),
            details=exc.details,
        )
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=envelope.model_dump(),
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Serialize FastAPI validation errors into the standard ErrorResponse envelope."""
    details = [
        {
            "loc": [str(part) for part in err.get("loc", ())],
            "msg": err.get("msg", ""),
            "type": err.get("type", ""),
        }
        for err in exc.errors()
    ]
    envelope = ErrorResponse(
        error=ErrorDetail(
            code="VALIDATION_ERROR",
            message="Request validation failed",
            request_id=request_id_ctx.get(),
            details=details,
        )
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=envelope.model_dump(),
    )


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
        conn = await asyncpg.connect(settings.database_url, timeout=2)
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
