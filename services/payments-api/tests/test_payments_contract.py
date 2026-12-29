import uuid
from collections.abc import AsyncGenerator

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.security import hash_api_key
from app.db.models import Merchant
from app.db.session import build_session_factory


@pytest.fixture
async def merchant_headers(
    postgres_container: str,
) -> AsyncGenerator[dict[str, str], None]:
    """Seed an active merchant and return valid X-API-Key headers."""
    raw_key = "ll_test_contract_key_12345"
    engine, factory = build_session_factory(postgres_container)
    async with factory() as session:
        async with session.begin():
            session.add(
                Merchant(
                    id=uuid.uuid4(),
                    name="contract-merchant",
                    api_key_hash=hash_api_key(raw_key),
                    is_active=True,
                )
            )
    try:
        yield {"X-API-Key": raw_key}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE TABLE idempotency_keys, merchants"))
        await engine.dispose()


async def test_openapi_schema_renders_payment_routes_and_examples(
    client: AsyncClient,
) -> None:
    """Verify /openapi.json documents both payment endpoints and schema examples."""
    resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    spec = resp.json()

    assert "/v1/payments" in spec["paths"]
    assert "post" in spec["paths"]["/v1/payments"]
    assert "/v1/payments/{payment_id}" in spec["paths"]
    assert "get" in spec["paths"]["/v1/payments/{payment_id}"]

    schemas = spec["components"]["schemas"]
    assert "examples" in schemas["CreatePaymentRequest"]
    assert "examples" in schemas["PaymentResponse"]
    assert "examples" in schemas["ErrorResponse"]


async def test_create_payment_accepts_integer_amount(
    client: AsyncClient, merchant_headers: dict[str, str]
) -> None:
    """Verify POST /v1/payments returns 201 with PaymentResponse for valid input."""
    src = str(uuid.uuid4())
    dst = str(uuid.uuid4())
    resp = await client.post(
        "/v1/payments",
        headers={**merchant_headers, "Idempotency-Key": "idem-contract-1"},
        json={
            "source_account_id": src,
            "destination_account_id": dst,
            "amount": 5000,
            "currency": "inr",
            "reference": "order-1042",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["source_account_id"] == src
    assert body["destination_account_id"] == dst
    assert body["amount"] == 5000
    assert body["currency"] == "INR"
    assert body["status"] == "PENDING"


@pytest.mark.parametrize("bad_amount", [10.5, 10.0, 0, -100, "5000"])
async def test_create_payment_rejects_invalid_amounts_with_standard_error(
    client: AsyncClient, merchant_headers: dict[str, str], bad_amount: object
) -> None:
    """Verify floats and non-positive amounts return standard ErrorResponse."""
    resp = await client.post(
        "/v1/payments",
        headers=merchant_headers,
        json={
            "source_account_id": str(uuid.uuid4()),
            "destination_account_id": str(uuid.uuid4()),
            "amount": bad_amount,
            "currency": "INR",
        },
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["request_id"] == resp.headers["x-request-id"]
    assert isinstance(body["error"]["details"], list)


async def test_get_payment_returns_standard_404_error(
    client: AsyncClient, merchant_headers: dict[str, str]
) -> None:
    """Verify GET /v1/payments/{id} returns standard ErrorResponse on 404."""
    payment_id = str(uuid.uuid4())
    resp = await client.get(f"/v1/payments/{payment_id}", headers=merchant_headers)
    assert resp.status_code == 404
    body = resp.json()
    assert body["error"]["code"] == "PAYMENT_NOT_FOUND"
    assert payment_id in body["error"]["message"]
    assert body["error"]["request_id"] == resp.headers["x-request-id"]
