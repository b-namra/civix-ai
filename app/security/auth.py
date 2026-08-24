"""Trusted identity-proxy adapter for FastAPI.

Production deployments must place Civix behind an OIDC-aware proxy and set a
shared secret on both sides. Direct client role headers are never accepted
without that secret.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status

from app.domain.enums import UserRole
from app.infrastructure.config import settings
from app.security.rbac import Permission, Principal


async def get_principal(
    x_civix_user_id: str | None = Header(default=None),
    x_civix_role: str | None = Header(default=None),
    x_civix_municipality_id: str | None = Header(default=None),
    x_civix_identity_secret: str | None = Header(default=None),
) -> Principal:
    expected = settings.identity_proxy_shared_secret
    if (
        not expected
        or not x_civix_identity_secret
        or not hmac.compare_digest(expected, x_civix_identity_secret)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A trusted identity proxy is required",
        )
    try:
        if x_civix_user_id is None or x_civix_role is None:
            raise ValueError
        return Principal(
            user_id=UUID(x_civix_user_id),
            role=UserRole(x_civix_role),
            municipality_id=UUID(x_civix_municipality_id) if x_civix_municipality_id else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid trusted identity") from exc


def require_permission(permission: Permission) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        principal: Principal = Depends(get_principal),  # noqa: B008
    ) -> Principal:
        if not principal.can(permission):
            raise HTTPException(status_code=403, detail=f"Missing permission: {permission.value}")
        return principal

    return dependency


__all__ = ["get_principal", "require_permission"]
