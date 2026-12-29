import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Header, status

from app.schemas.errors import ErrorResponse
from app.schemas.payments import CreatePaymentRequest, PaymentResponse, PaymentStatus

router = APIRouter(prefix="/v1/payments", tags=["Payments"])


class APIError(Exception):
    """Domain/HTTP error serialized using the standard ErrorResponse envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=PaymentResponse,
    summary="Create a payment",
    description="Initiate a payment between two accounts using integer minor units.",
    responses={
        400: {"model": ErrorResponse, "description": "Bad request"},
        409: {"model": ErrorResponse, "description": "Idempotency conflict"},
        422: {"model": ErrorResponse, "description": "Validation error"},
    },
)
async def create_payment(
    payload: CreatePaymentRequest,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="Client-supplied key to safely retry payment creation.",
    ),
) -> PaymentResponse:
    """Contract stub for creating a payment."""
    _ = idempotency_key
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
        404: {"model": ErrorResponse, "description": "Payment not found"},
        422: {"model": ErrorResponse, "description": "Invalid UUID"},
    },
)
async def get_payment(payment_id: uuid.UUID) -> PaymentResponse:
    """Contract stub for retrieving a payment by ID."""
    raise APIError(
        status_code=status.HTTP_404_NOT_FOUND,
        code="PAYMENT_NOT_FOUND",
        message=f"Payment {payment_id} was not found",
    )
