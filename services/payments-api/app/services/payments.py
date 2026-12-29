import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.db.models import (
    EntryDirection,
    IdempotencyKey,
    IdempotencyStatus,
    Payment,
    PaymentStatus,
)
from app.domain.money import Money
from app.schemas.payments import CreatePaymentRequest, PaymentResponse
from app.services.ledger import (
    AccountNotFoundError,
    CurrencyMismatchError,
    PostingLeg,
    _post_transaction_in_tx,
)


def compute_request_hash(payload: CreatePaymentRequest) -> str:
    """Compute a deterministic SHA-256 hash of the canonical request payload."""
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def create_idempotent_payment(
    session: AsyncSession,
    *,
    merchant_id: uuid.UUID,
    idempotency_key: str,
    payload: CreatePaymentRequest,
) -> tuple[int, dict[str, Any]]:
    """Process a payment idempotently using INSERT ... ON CONFLICT DO NOTHING."""
    from app.config import settings

    request_hash = compute_request_hash(payload)
    now = datetime.now(tz=UTC)
    stale_before = now - timedelta(seconds=settings.idempotency_lock_timeout_seconds)

    # Clear any read-only autobegin transaction from prior auth dependency lookups.
    if session.in_transaction():
        await session.rollback()

    async with session.begin():
        insert_stmt = (
            pg_insert(IdempotencyKey)
            .values(
                merchant_id=merchant_id,
                key=idempotency_key,
                request_hash=request_hash,
                status=IdempotencyStatus.IN_PROGRESS,
                locked_at=now,
            )
            .on_conflict_do_nothing(index_elements=["merchant_id", "key"])
            .returning(IdempotencyKey.key)
        )
        claimed_key = await session.scalar(insert_stmt)

        # Reclaim the key atomically if stuck IN_PROGRESS past the timeout.
        if claimed_key is None:
            reclaim_stmt = (
                update(IdempotencyKey)
                .where(
                    IdempotencyKey.merchant_id == merchant_id,
                    IdempotencyKey.key == idempotency_key,
                    IdempotencyKey.status == IdempotencyStatus.IN_PROGRESS,
                    IdempotencyKey.request_hash == request_hash,
                    IdempotencyKey.locked_at < stale_before,
                )
                .values(locked_at=now, updated_at=now)
                .returning(IdempotencyKey.key)
            )
            claimed_key = await session.scalar(reclaim_stmt)

        if claimed_key is not None:
            try:
                tx = await _post_transaction_in_tx(
                    session,
                    legs=[
                        PostingLeg(
                            account_id=payload.source_account_id,
                            direction=EntryDirection.DEBIT,
                            money=Money(payload.amount, payload.currency),
                        ),
                        PostingLeg(
                            account_id=payload.destination_account_id,
                            direction=EntryDirection.CREDIT,
                            money=Money(payload.amount, payload.currency),
                        ),
                    ],
                    idempotency_key=f"{merchant_id}:{idempotency_key}",
                    reference=payload.reference,
                )
            except AccountNotFoundError as exc:
                raise APIError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="ACCOUNT_NOT_FOUND",
                    message=str(exc),
                ) from exc
            except CurrencyMismatchError as exc:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="CURRENCY_MISMATCH",
                    message=str(exc),
                ) from exc
            except IntegrityError as exc:
                raise APIError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="INSUFFICIENT_FUNDS",
                    message="Source account has insufficient funds",
                ) from exc

            payment = Payment(
                id=uuid.uuid4(),
                merchant_id=merchant_id,
                source_account_id=payload.source_account_id,
                destination_account_id=payload.destination_account_id,
                ledger_transaction_id=tx.id,
                amount_minor=payload.amount,
                currency=payload.currency,
                status=PaymentStatus.COMPLETED,
                reference=payload.reference,
            )
            session.add(payment)
            await session.flush()

            response_model = PaymentResponse(
                id=payment.id,
                source_account_id=payment.source_account_id,
                destination_account_id=payment.destination_account_id,
                amount=payment.amount_minor,
                currency=payment.currency,
                status=payment.status,
                reference=payment.reference,
                created_at=payment.created_at,
            )
            response_body = response_model.model_dump(mode="json")

            await session.execute(
                update(IdempotencyKey)
                .where(
                    IdempotencyKey.merchant_id == merchant_id,
                    IdempotencyKey.key == idempotency_key,
                )
                .values(
                    status=IdempotencyStatus.COMPLETED,
                    response_code=status.HTTP_201_CREATED,
                    response_body=response_body,
                )
            )
            return status.HTTP_201_CREATED, response_body

    # Key already exists: inspect stored status outside the write transaction.
    existing = await session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.merchant_id == merchant_id,
            IdempotencyKey.key == idempotency_key,
        )
    )
    if existing is None:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="IDEMPOTENCY_CONFLICT",
            message="Idempotency key state unavailable; please retry",
        )

    if existing.request_hash != request_hash:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="IDEMPOTENCY_PAYLOAD_MISMATCH",
            message="Idempotency-Key reused with different request parameters",
        )

    if existing.status == IdempotencyStatus.COMPLETED:
        return (
            existing.response_code or status.HTTP_201_CREATED,
            existing.response_body or {},
        )

    if existing.status == IdempotencyStatus.IN_PROGRESS:
        raise APIError(
            status_code=status.HTTP_409_CONFLICT,
            code="IDEMPOTENCY_IN_PROGRESS",
            message="A request with this Idempotency-Key is already in progress",
        )

    return (
        existing.response_code or status.HTTP_422_UNPROCESSABLE_CONTENT,
        existing.response_body or {},
    )


async def get_payment_for_merchant(
    session: AsyncSession,
    *,
    merchant_id: uuid.UUID,
    payment_id: uuid.UUID,
) -> PaymentResponse:
    """Fetch a payment belonging to the authenticated merchant."""
    payment = await session.scalar(
        select(Payment).where(
            Payment.id == payment_id,
            Payment.merchant_id == merchant_id,
        )
    )
    if payment is None:
        raise APIError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PAYMENT_NOT_FOUND",
            message=f"Payment {payment_id} was not found",
        )

    return PaymentResponse(
        id=payment.id,
        source_account_id=payment.source_account_id,
        destination_account_id=payment.destination_account_id,
        amount=payment.amount_minor,
        currency=payment.currency,
        status=payment.status,
        reference=payment.reference,
        created_at=payment.created_at,
    )


async def prune_expired_idempotency_keys(
    session: AsyncSession, *, retention_hours: int = 24
) -> int:
    """Delete idempotency_keys older than retention_hours (Stripe 24h rule)."""
    cutoff = datetime.now(tz=UTC) - timedelta(hours=retention_hours)
    async with session.begin():
        result = await session.execute(
            delete(IdempotencyKey).where(IdempotencyKey.created_at < cutoff)
        )
        return int(result.rowcount or 0)
