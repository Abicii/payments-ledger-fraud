from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Money:
    """Immutable value object storing money in integer minor units (e.g., paise)."""

    amount: int
    currency: str

    def __post_init__(self) -> None:
        # Guard against bool too, since bool is a subclass of int in Python.
        if isinstance(self.amount, bool) or not isinstance(self.amount, int):
            raise TypeError(
                "Money amount must be an int in minor units, "
                f"got {type(self.amount).__name__}"
            )

        normalized_currency = self.currency.strip().upper()
        if len(normalized_currency) != 3 or not normalized_currency.isalpha():
            raise ValueError(
                f"Currency must be a 3-letter ISO code, got {self.currency!r}"
            )
        object.__setattr__(self, "currency", normalized_currency)

    @classmethod
    def zero(cls, currency: str) -> "Money":
        """Return a zero-amount Money instance for the given currency."""
        return cls(amount=0, currency=currency)

    def _assert_same_currency(self, other: "Money") -> None:
        if not isinstance(other, Money):
            raise TypeError(f"Expected Money, got {type(other).__name__}")
        if self.currency != other.currency:
            raise ValueError(
                "Currency mismatch: cannot combine "
                f"{self.currency} and {other.currency}"
            )

    def __add__(self, other: "Money") -> "Money":
        self._assert_same_currency(other)
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def __sub__(self, other: "Money") -> "Money":
        self._assert_same_currency(other)
        return Money(amount=self.amount - other.amount, currency=self.currency)

    def __neg__(self) -> "Money":
        return Money(amount=-self.amount, currency=self.currency)

    @property
    def is_zero(self) -> bool:
        """Return True if the amount is zero."""
        return self.amount == 0

    def format_major(self) -> str:
        """Format minor units as a 2-decimal string (e.g., 1050 INR -> '10.50 INR')."""
        sign = "-" if self.amount < 0 else ""
        abs_amount = abs(self.amount)
        major, minor = divmod(abs_amount, 100)
        return f"{sign}{major}.{minor:02d} {self.currency}"
