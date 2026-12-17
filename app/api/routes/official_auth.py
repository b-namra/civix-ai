"""Official sign-in. There is deliberately no sign-up endpoint."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.road_update_schemas import LoginRequest, LoginResponse, OfficialResponse
from app.infrastructure.database import get_db
from app.security.sessions import (
    LOGIN_FAILED,
    LoginError,
    OfficialIdentity,
    get_official,
    login,
    resolve_token,
    revoke,
)

router = APIRouter(prefix="/auth/official", tags=["official-auth"])

#: Per-address limit on login attempts, on top of the per-account lockout.
_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
ATTEMPTS_PER_WINDOW = 20
WINDOW_SECONDS = 300.0


def _too_many(address: str) -> bool:
    now = time.monotonic()
    attempts = _ATTEMPTS[address]
    while attempts and now - attempts[0] > WINDOW_SECONDS:
        attempts.popleft()
    attempts.append(now)
    return len(attempts) > ATTEMPTS_PER_WINDOW


def _official(identity: OfficialIdentity) -> OfficialResponse:
    return OfficialResponse(
        username=identity.username,
        display_name=identity.display_name,
        role=identity.principal.role.value,
        municipality_id=identity.principal.municipality_id,
        municipality_name=identity.municipality_name,
        session_expires_at=identity.expires_at,
    )


@router.post("/login", response_model=LoginResponse)
async def official_login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> LoginResponse:
    address = request.client.host if request.client else "unknown"
    if _too_many(address):
        raise HTTPException(
            status_code=429, detail={"code": "TOO_MANY_ATTEMPTS", "message": LOGIN_FAILED}
        )
    try:
        token, session = await login(db, payload.username, payload.password)
    except LoginError as exc:
        raise HTTPException(
            status_code=401, detail={"code": "LOGIN_FAILED", "message": str(exc)}
        ) from exc
    identity = await resolve_token(db, token)
    assert identity is not None
    return LoginResponse(token=token, expires_at=session.expires_at, official=_official(identity))


@router.post("/logout", status_code=204)
async def official_logout(
    identity: OfficialIdentity = Depends(get_official),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> None:
    await revoke(db, identity.session_id)


@router.get("/me", response_model=OfficialResponse)
async def official_me(
    identity: OfficialIdentity = Depends(get_official),  # noqa: B008
) -> OfficialResponse:
    return _official(identity)
