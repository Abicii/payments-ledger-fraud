import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, status

from app.core.exceptions import APIError
from app.core.security import require_merchant
from app.db.models import Merchant
from app.schemas.errors import ErrorResponse
from app.schemas.payments import CreatePaymentRequest, PaymentResponse, PaymentStatus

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
    _merchant: Annotated[Merchant, Depends(require_merchant)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Client-supplied key to safely retry payment creation.",
        ),
    ] = None,
) -> PaymentResponse:
    """Contract stub for creating a payment."""
    if not idempotency_key or not idempotency_key.strip():
        raise APIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="MISSING_IDEMPOTENCY_KEY",
            message="Idempotency-Key header is required",
        )

    return PaymentResponse(
        id=uuid.uuid4(),
        source_account_id=payload.source_account_id,
        destination_account_id=payload.destination_account_id,
        amount=payload.amount,
        currency=payload.currency,
        status=PaymentStatus.PENDING,
        reference=payload.reference,
        created_at=datetime.now(tz=UTC),
    )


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
    _merchant: Annotated[Merchant, Depends(require_merchant)],
) -> PaymentResponse:
    """Contract stub for retrieving a payment by ID."""
    raise APIError(
        status_code=status.HTTP_404_NOT_FOUND,
        code="PAYMENT_NOT_FOUND",
        message=f"Payment {payment_id} was not found",
    )
