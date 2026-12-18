"""The official screen's door to the one Civix login.

Same accounts and sessions as ``/auth/*``; this login only lets official
roles in, and its responses keep the shape the official screen already reads.
A token from here works on every endpoint, and vice versa.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import ATTEMPTS, signed_in, too_many
from app.application.road_update_schemas import LoginRequest, LoginResponse, OfficialResponse
from app.infrastructure.database import get_db
from app.security.sessions import (
    OFFICIAL_ROLES,
    AccountIdentity,
    LoginError,
    get_official,
    login,
    revoke,
)

router = APIRouter(prefix="/auth/official", tags=["official-auth"])

#: Shared with ``/auth/login`` so one address can't double its attempts.
_ATTEMPTS = ATTEMPTS


def _official(identity: AccountIdentity) -> OfficialResponse:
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
    too_many(request)
    try:
        token, session = await login(
            db, payload.username, payload.password, client=payload.client, roles=OFFICIAL_ROLES
        )
    except LoginError as exc:
        raise HTTPException(
            status_code=401, detail={"code": "LOGIN_FAILED", "message": str(exc)}
        ) from exc
    identity = await signed_in(db, token)
    return LoginResponse(token=token, expires_at=session.expires_at, official=_official(identity))


@router.post("/logout", status_code=204)
async def official_logout(
    identity: AccountIdentity = Depends(get_official),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> None:
    await revoke(db, identity.session_id)


@router.get("/me", response_model=OfficialResponse)
async def official_me(
    identity: AccountIdentity = Depends(get_official),  # noqa: B008
) -> OfficialResponse:
    return _official(identity)
