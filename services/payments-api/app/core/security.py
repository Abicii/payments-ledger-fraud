import hashlib
import hmac
from typing import Annotated

from fastapi import Depends, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import APIError
from app.db.models import Merchant
from app.db.session import get_session

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Merchant API key passed in the X-API-Key header.",
)


def hash_api_key(raw_key: str) -> str:
    """Return the lowercase SHA-256 hex digest of a raw API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


async def require_merchant(
    api_key: Annotated[str | None, Security(api_key_header)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Merchant:
    """Authenticate merchant via SHA-256 hash lookup and constant-time compare."""
    if not api_key:
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHORIZED",
            message="Missing or invalid API key",
        )

    candidate_hash = hash_api_key(api_key)
    merchant = await session.scalar(
        select(Merchant).where(
            Merchant.api_key_hash == candidate_hash,
            Merchant.is_active.is_(True),
        )
    )

    if merchant is None or not hmac.compare_digest(
        candidate_hash, merchant.api_key_hash
    ):
        raise APIError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHORIZED",
            message="Missing or invalid API key",
        )

    return merchant
