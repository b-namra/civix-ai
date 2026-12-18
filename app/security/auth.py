"""Request authentication for every API route: the one Civix login.

``get_principal`` and ``require_permission`` keep the names the incident,
observation, media and operations routes already import, but they now read
the bearer session from :mod:`app.security.sessions` (the same login that
officials, citizens and the mobile app use). The old trusted identity-proxy
headers and their shared secret are gone; a request can't name its own role.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException

from app.security.rbac import Permission, Principal
from app.security.sessions import AccountIdentity, get_account, get_optional_account


async def get_principal(
    identity: AccountIdentity = Depends(get_account),  # noqa: B008
) -> Principal:
    """The signed-in user (any role). 401 without a valid session."""
    return identity.principal


async def get_optional_principal(
    identity: AccountIdentity | None = Depends(get_optional_account),  # noqa: B008
) -> Principal | None:
    """The signed-in user, or ``None`` for an anonymous request."""
    return identity.principal if identity else None


def require_permission(permission: Permission) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        principal: Principal = Depends(get_principal),  # noqa: B008
    ) -> Principal:
        if not principal.can(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission: {permission.value}")
        return principal

    return dependency


__all__ = ["get_optional_principal", "get_principal", "require_permission"]
