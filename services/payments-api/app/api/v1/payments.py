import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.core.security import require_merchant
from app.db.models import Merchant
from app.db.session import get_session
from app.schemas.errors import ErrorResponse
from app.schemas.payments import CreatePaymentRequest, PaymentResponse
from app.services.payments import create_idempotent_payment, get_payment_for_merchant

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
    },
)
async def create_payment(
    payload: CreatePaymentRequest,
    merchant: Annotated[Merchant, Depends(require_merchant)],
    session: Annotated[AsyncSession, Depends(get_session)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Client-supplied key to safely retry payment creation.",
        ),
    ] = None,
) -> JSONResponse:
    """Create a payment idempotently and post a double-entry ledger transaction."""
    if not idempotency_key or not idempotency_key.strip():
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="MISSING_IDEMPOTENCY_KEY",
            message="Idempotency-Key header is required",
        )

    status_code, body = await create_idempotent_payment(
        session,
        merchant_id=merchant.id,
        idempotency_key=idempotency_key.strip(),
        payload=payload,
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
    },
)
async def get_payment(
    payment_id: uuid.UUID,
    merchant: Annotated[Merchant, Depends(require_merchant)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PaymentResponse:
    """Retrieve a payment belonging to the authenticated merchant."""
    return await get_payment_for_merchant(
        session, merchant_id=merchant.id, payment_id=payment_id
    )
