import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.domain.money import Money
from app.schemas.money import MoneySchema


def test_avoids_float_rounding_problem() -> None:
    """Verify integer minor-unit arithmetic avoids binary float drift (0.1 + 0.2)."""
    # Classic float drift: 0.1 + 0.2 != 0.3
    assert 0.1 + 0.2 != 0.3

    # Exact integer paise arithmetic: 10 + 20 == 30
    total = Money(10, "INR") + Money(20, "INR")
    assert total == Money(30, "INR")
    assert total.amount == 30
    assert total.format_major() == "0.30 INR"


@pytest.mark.parametrize("bad_amount", [10.5, 10.0, True, False, "100", None])
def test_money_rejects_non_integer_amounts(bad_amount: object) -> None:
    """Ensure Money raises TypeError for floats, booleans, strings, and None."""
    with pytest.raises(TypeError):
        Money(amount=bad_amount, currency="INR")  # type: ignore[arg-type]


def test_money_currency_validation_and_arithmetic() -> None:
    """Ensure currency codes are normalized and cross-currency math is blocked."""
    a = Money(1050, "inr")
    b = Money(250, "INR")
    assert a.currency == "INR"
    assert (a - b) == Money(800, "INR")
    assert (-b) == Money(-250, "INR")
    assert Money.zero("INR").is_zero

    with pytest.raises(ValueError, match="Currency mismatch"):
        _ = Money(100, "INR") + Money(100, "USD")

    with pytest.raises(ValueError, match="3-letter ISO code"):
        Money(100, "IN1")


async def test_api_rejects_float_amounts() -> None:
    """Verify FastAPI + MoneySchema rejects floats (10.5 and 10.0) with 422."""
    test_app = FastAPI()

    @test_app.post("/money")
    def echo_money(payload: MoneySchema) -> dict[str, int | str]:
        money = payload.to_money()
        return {"amount": money.amount, "currency": money.currency}

    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for invalid_payload in [
            {"amount": 10.5, "currency": "INR"},
            {"amount": 10.0, "currency": "INR"},
            {"amount": "100", "currency": "INR"},
            {"amount": True, "currency": "INR"},
        ]:
            resp = await client.post("/money", json=invalid_payload)
            assert resp.status_code == 422

        valid_resp = await client.post(
            "/money", json={"amount": 1050, "currency": "inr"}
        )
        assert valid_resp.status_code == 200
        assert valid_resp.json() == {"amount": 1050, "currency": "INR"}
