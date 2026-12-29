import uuid
from typing import Annotated

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.core.rate_limit import enforce_merchant_rate_limit
from app.core.redis import (
    get_cached_idempotency,
    get_redis_client,
    set_cached_idempotency,
)
from app.db.models import Merchant
from app.db.session import get_session
from app.schemas.errors import ErrorResponse
from app.schemas.payments import CreatePaymentRequest, PaymentResponse
from app.services.payments import (
    compute_request_hash,
    create_idempotent_payment,
    get_payment_for_merchant,
)

router = APIRouter(prefix="/v1/payments", tags=["Payments"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=PaymentResponse,
    summary="Create a payment",
    description="Initiate a payment between two accounts using integer minor units.",
    responses={
        400: {"model": ErrorResponse, "description": "Bad request"},
        401: {"model": ErrorResponse, "description": "Missing or invalid API key"},
        409: {"model": ErrorResponse, "description": "Idempotency conflict"},
        422: {"model": ErrorResponse, "description": "Validation error"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
async def create_payment(
    payload: CreatePaymentRequest,
    merchant: Annotated[Merchant, Depends(enforce_merchant_rate_limit)],
    session: Annotated[AsyncSession, Depends(get_session)],
    redis_client: Annotated[aioredis.Redis, Depends(get_redis_client)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Client-supplied key to safely retry payment creation.",
        ),
    ] = None,
) -> JSONResponse:
    """Create a payment idempotently with Redis cache-aside and Postgres truth."""
    if not idempotency_key or not idempotency_key.strip():
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="MISSING_IDEMPOTENCY_KEY",
            message="Idempotency-Key header is required",
        )

    from app.config import settings

    clean_key = idempotency_key.strip()
    merchant_id = merchant.id
    request_hash = compute_request_hash(payload)

    cached = await get_cached_idempotency(
        redis_client, merchant_id=merchant_id, key=clean_key
    )
    if cached is not None:
        if cached.get("request_hash") != request_hash:
            raise APIError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="IDEMPOTENCY_PAYLOAD_MISMATCH",
                message="Idempotency-Key reused with different request parameters",
            )
        return JSONResponse(
            status_code=int(cached["response_code"]),
            content=cached["response_body"],
        )

    status_code, body = await create_idempotent_payment(
        session,
        merchant_id=merchant_id,
        idempotency_key=clean_key,
        payload=payload,
    )
    if status_code == status.HTTP_201_CREATED:
        await set_cached_idempotency(
            redis_client,
            merchant_id=merchant_id,
            key=clean_key,
            request_hash=request_hash,
            response_code=status_code,
            response_body=body,
            ttl_seconds=settings.idempotency_cache_ttl_seconds,
        )
    return JSONResponse(status_code=status_code, content=body)


@router.get(
    "/{payment_id}",
    response_model=PaymentResponse,
    summary="Get payment by ID",
    description="Retrieve the current status and details of a payment.",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid API key"},
        404: {"model": ErrorResponse, "description": "Payment not found"},
        422: {"model": ErrorResponse, "description": "Invalid UUID"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
async def get_payment(
    payment_id: uuid.UUID,
    merchant: Annotated[Merchant, Depends(enforce_merchant_rate_limit)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PaymentResponse:
    """Retrieve a payment belonging to the authenticated merchant."""
    return await get_payment_for_merchant(
        session, merchant_id=merchant.id, payment_id=payment_id
    )
