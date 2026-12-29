from typing import Any

from pydantic import BaseModel, ConfigDict


class ErrorDetail(BaseModel):
    """Structured error payload returned by all API error responses."""

    code: str
    message: str
    request_id: str | None = None
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    """Standard error envelope for 4xx and 5xx responses."""

    error: ErrorDetail

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "error": {
                        "code": "PAYMENT_NOT_FOUND",
                        "message": (
                            "Payment 550e8400-e29b-41d4-a716-446655440000 "
                            "was not found"
                        ),
                        "request_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
                        "details": None,
                    }
                }
            ]
        }
    )
