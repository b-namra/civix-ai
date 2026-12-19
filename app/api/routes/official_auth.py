"""The one sign-in: officials, citizens and the mobile app all use it.

Official accounts are made by an administrator script. A citizen can sign up, and
that can only ever create a CITIZEN. The old ``/auth/official/*`` paths still work
and are the same handlers.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.road_update_schemas import (
    LoginRequest,
    LoginResponse,
    OfficialResponse,
    RegisterRequest,
)
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.security.sessions import (
    LOGIN_FAILED,
    LoginError,
    OfficialIdentity,
    UsernameTaken,
    get_identity,
    login,
    register_citizen,
    resolve_token,
    revoke,
)

router = APIRouter(tags=["auth"])

#: ``/auth/*`` is the name to use; ``/auth/official/*`` is kept for existing clients.
_PATHS = ("/auth", "/auth/official")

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


async def _signed_in(db: AsyncSession, username: str, password: str) -> LoginResponse:
    try:
        token, session = await login(db, username, password)
    except LoginError as exc:
        raise HTTPException(
            status_code=401, detail={"code": "LOGIN_FAILED", "message": str(exc)}
        ) from exc
    identity = await resolve_token(db, token)
    assert identity is not None
    return LoginResponse(token=token, expires_at=session.expires_at, official=_official(identity))


async def auth_login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> LoginResponse:
    address = request.client.host if request.client else "unknown"
    if _too_many(address):
        raise HTTPException(
            status_code=429, detail={"code": "TOO_MANY_ATTEMPTS", "message": LOGIN_FAILED}
        )
    return await _signed_in(db, payload.username, payload.password)


async def auth_register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> LoginResponse:
    """Sign up as a citizen and sign in. Only ever creates a CITIZEN."""
    address = request.client.host if request.client else "unknown"
    if _too_many(address):
        raise HTTPException(
            status_code=429, detail={"code": "TOO_MANY_ATTEMPTS", "message": "Try again later."}
        )
    municipality_code = payload.municipality_code or settings.default_municipality_code
    if municipality_code is None:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SIGNUP", "message": "Choose a municipality."},
        )
    try:
        await register_citizen(
            db,
            username=payload.username,
            password=payload.password,
            municipality_code=municipality_code,
            display_name=payload.display_name,
        )
    except UsernameTaken as exc:
        raise HTTPException(
            status_code=409, detail={"code": "USERNAME_TAKEN", "message": "That username is taken."}
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "INVALID_SIGNUP", "message": str(exc)}
        ) from exc
    return await _signed_in(db, payload.username, payload.password)


async def auth_logout(
    identity: OfficialIdentity = Depends(get_identity),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> None:
    await revoke(db, identity.session_id)


async def auth_me(
    identity: OfficialIdentity = Depends(get_identity),  # noqa: B008
) -> OfficialResponse:
    return _official(identity)


for _prefix in _PATHS:
    router.add_api_route(
        f"{_prefix}/login", auth_login, methods=["POST"], response_model=LoginResponse
    )
    router.add_api_route(f"{_prefix}/logout", auth_logout, methods=["POST"], status_code=204)
    router.add_api_route(f"{_prefix}/me", auth_me, methods=["GET"], response_model=OfficialResponse)
router.add_api_route(
    "/auth/register", auth_register, methods=["POST"], response_model=LoginResponse, status_code=201
)
