"""Who is calling, for every route that needs to know.

There is one login (``app/security/sessions.py``). A caller proves who they are
with ``Authorization: Bearer <token>``; the role and municipality come from the
database. Nothing in a request, and no shared secret, can name a role.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import get_db
from app.security.rbac import NO_WARDS_DETAIL, Permission, Principal
from app.security.sessions import OfficialIdentity, get_identity, resolve_token


async def get_principal(
    identity: OfficialIdentity = Depends(get_identity),  # noqa: B008
) -> Principal:
    """The signed-in caller, of any role. 401 without a valid session."""
    return identity.principal


async def optional_principal(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Principal | None:
    """The signed-in caller, or ``None`` for an anonymous request.

    A token that is present but invalid is an error, not "anonymous": silently
    downgrading would hide an expired session from the app.
    """
    if authorization is None:
        return None
    identity = await resolve_token(
        db, authorization[7:].strip() if authorization[:7].lower() == "bearer " else ""
    )
    # The lookup was read-only. End its transaction now so the connection is not held
    # for the rest of the request.
    await db.rollback()
    if identity is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "SESSION_EXPIRED", "message": "Your session has ended. Sign in again."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return identity.principal


def require_permission(permission: Permission) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        principal: Principal = Depends(get_principal),  # noqa: B008
    ) -> Principal:
        if principal.wards_missing:
            raise HTTPException(status_code=403, detail=NO_WARDS_DETAIL)
        if not principal.can(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission: {permission.value}")
        return principal

    return dependency


__all__ = ["get_principal", "optional_principal", "require_permission"]
