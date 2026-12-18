"""The one Civix login, shared by officials, citizens and the mobile app.

* ``POST /auth/login``: any account; returns a bearer token.
* ``POST /auth/register``: makes a ``CITIZEN`` account (never any other role).
* ``POST /auth/logout`` and ``GET /auth/me``: any signed-in account.

Every protected endpoint takes the same ``Authorization: Bearer <token>``.
The official screen's ``/auth/official/*`` routes are the same login, limited
to official roles.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.road_update_schemas import (
    AccountLoginResponse,
    AccountResponse,
    LoginRequest,
    RegisterRequest,
)
from app.infrastructure.database import get_db
from app.security.sessions import (
    LOGIN_FAILED,
    AccountIdentity,
    LoginError,
    RegistrationError,
    get_account,
    login,
    register_citizen,
    resolve_token,
    revoke,
)

router = APIRouter(prefix="/auth", tags=["auth"])

#: Per-address limit on login and sign-up attempts, on top of the per-account lockout.
ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
ATTEMPTS_PER_WINDOW = 20
WINDOW_SECONDS = 300.0


def too_many(request: Request) -> None:
    address = request.client.host if request.client else "unknown"
    now = time.monotonic()
    attempts = ATTEMPTS[address]
    while attempts and now - attempts[0] > WINDOW_SECONDS:
        attempts.popleft()
    attempts.append(now)
    if len(attempts) > ATTEMPTS_PER_WINDOW:
        raise HTTPException(
            status_code=429, detail={"code": "TOO_MANY_ATTEMPTS", "message": LOGIN_FAILED}
        )


def account_view(identity: AccountIdentity) -> AccountResponse:
    return AccountResponse(
        username=identity.username,
        display_name=identity.display_name,
        role=identity.principal.role.value,
        is_official=identity.is_official,
        municipality_id=identity.principal.municipality_id,
        municipality_name=identity.municipality_name,
        session_expires_at=identity.expires_at,
        client=identity.client,
    )


async def signed_in(db: AsyncSession, token: str) -> AccountIdentity:
    identity = await resolve_token(db, token)
    assert identity is not None
    return identity


@router.post("/login", response_model=AccountLoginResponse)
async def account_login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> AccountLoginResponse:
    too_many(request)
    try:
        token, session = await login(db, payload.username, payload.password, client=payload.client)
    except LoginError as exc:
        raise HTTPException(
            status_code=401, detail={"code": "LOGIN_FAILED", "message": str(exc)}
        ) from exc
    identity = await signed_in(db, token)
    return AccountLoginResponse(
        token=token, expires_at=session.expires_at, account=account_view(identity)
    )


@router.post("/register", response_model=AccountLoginResponse, status_code=201)
async def account_register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> AccountLoginResponse:
    too_many(request)
    try:
        token, session = await register_citizen(
            db, payload.username, payload.password, payload.display_name, client=payload.client
        )
    except RegistrationError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "REGISTRATION_FAILED", "message": str(exc)}
        ) from exc
    identity = await signed_in(db, token)
    return AccountLoginResponse(
        token=token, expires_at=session.expires_at, account=account_view(identity)
    )


@router.post("/logout", status_code=204)
async def account_logout(
    identity: AccountIdentity = Depends(get_account),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> None:
    await revoke(db, identity.session_id)


@router.get("/me", response_model=AccountResponse)
async def account_me(
    identity: AccountIdentity = Depends(get_account),  # noqa: B008
) -> AccountResponse:
    return account_view(identity)
