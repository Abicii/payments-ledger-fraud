import enum
import uuid
from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)


class PaymentStatus(enum.StrEnum):
    """Lifecycle states for a payment."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REVERSED = "REVERSED"


class CreatePaymentRequest(BaseModel):
    """Request body for initiating a payment."""

    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount: StrictInt = Field(
        ...,
        gt=0,
        description="Payment amount in integer minor units (e.g., paise)",
    )
    currency: str = Field(..., min_length=3, max_length=3)
    reference: str | None = Field(default=None, max_length=255)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("Currency must be a 3-letter alphabetic ISO code")
        return normalized

    @model_validator(mode="after")
    def validate_distinct_accounts(self) -> "CreatePaymentRequest":
        if self.source_account_id == self.destination_account_id:
            raise ValueError("source_account_id and destination_account_id must differ")
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "source_account_id": "11111111-1111-1111-1111-111111111111",
                    "destination_account_id": "22222222-2222-2222-2222-222222222222",
                    "amount": 5000,
                    "currency": "INR",
                    "reference": "order-1042",
                }
            ]
        }
    )


class PaymentResponse(BaseModel):
    """Response body representing a payment resource."""

    id: uuid.UUID
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount: int
    currency: str
    status: PaymentStatus
    reference: str | None = None
    created_at: datetime

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "550e8400-e29b-41d4-a716-446655440000",
                    "source_account_id": "11111111-1111-1111-1111-111111111111",
                    "destination_account_id": "22222222-2222-2222-2222-222222222222",
                    "amount": 5000,
                    "currency": "INR",
                    "status": "PENDING",
                    "reference": "order-1042",
                    "created_at": "2026-12-29T13:00:00Z",
                }
            ]
        }
    )
