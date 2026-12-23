from pydantic import BaseModel, Field, StrictInt, field_validator

from app.domain.money import Money


class MoneySchema(BaseModel):
    """API schema that enforces integer minor units (rejecting floats)."""

    amount: StrictInt = Field(..., description="Amount in minor units (e.g., paise)")
    currency: str = Field(..., min_length=3, max_length=3, examples=["INR"])

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("Currency must be a 3-letter alphabetic ISO code")
        return normalized

    def to_money(self) -> Money:
        """Convert validated API input to the Money domain value object."""
        return Money(amount=self.amount, currency=self.currency)
