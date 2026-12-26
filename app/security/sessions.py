"""The one sign-in for the whole API: password check, session tokens, request dependencies.

Officials, citizens and the mobile app all sign in here and send the same
``Authorization: Bearer <token>``. What a person may do comes from the role on
their ``users`` row, never from anything in the request.

How it works
------------
1. ``POST /auth/official/login`` checks the username and password. After
   ``official_login_max_failures`` wrong passwords in a row the account is
   locked for ``official_login_lockout_minutes``. Every failure gets the same
   message, so the response never says whether the username exists.
2. On success the server makes a random 256-bit token, stores only its SHA-256
   hash in ``official_sessions`` with an expiry time, and returns the token
   once. The browser sends it back as ``Authorization: Bearer <token>``.
3. Each protected request hashes the token, looks it up, and checks it isn't
   expired or revoked and that the user is still active and still an official.
   The role and municipality come from the ``users`` row, never the request.
4. Logout revokes the session. Routing and the public map need no sign-in.
5. Citizens create their own account with ``register_citizen``; that can only ever
   make a CITIZEN. Official accounts are created by an administrator script.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.boundaries.placement import is_served
from app.domain.core_models import Municipality, StaffWard, User, Ward
from app.domain.enums import UserRole
from app.domain.models import OfficialCredential, OfficialSession
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.security.passwords import DUMMY_HASH, hash_password, verify_password
from app.security.rbac import NO_WARDS_DETAIL, Permission, Principal

LOGIN_FAILED = "Wrong username or password, or the account is locked. Try again later."
OFFICIAL_ROLES = frozenset(UserRole) - {UserRole.CITIZEN}


class LoginError(Exception):
    pass


class UsernameTaken(Exception):
    pass


@dataclass(frozen=True)
class OfficialIdentity:
    principal: Principal
    session_id: uuid.UUID
    username: str
    display_name: str | None
    municipality_name: str | None
    expires_at: datetime
    ward_codes: tuple[str, ...] = ()
    #: Limited to ``ward_codes`` (which may be empty: then it needs new wards).
    ward_limited: bool = False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_username(username: str) -> str:
    return username.strip().lower()


async def login(
    db: AsyncSession, username: str, password: str, now: datetime | None = None
) -> tuple[str, OfficialSession]:
    """Return ``(token, session)`` or raise :class:`LoginError` with one generic message."""
    now = now or datetime.now(tz=UTC)
    row = (
        await db.execute(
            select(OfficialCredential, User)
            .join(User, User.id == OfficialCredential.user_id)
            .where(OfficialCredential.username == normalize_username(username))
        )
    ).first()
    if row is None:
        verify_password(password, DUMMY_HASH)  # same work as a real check
        raise LoginError(LOGIN_FAILED)
    credential, user = row
    if credential.locked_until is not None and credential.locked_until > now:
        verify_password(password, DUMMY_HASH)
        raise LoginError(LOGIN_FAILED)
    if not verify_password(password, credential.password_hash):
        credential.failed_attempts += 1
        if credential.failed_attempts >= settings.official_login_max_failures:
            credential.locked_until = now + timedelta(
                minutes=settings.official_login_lockout_minutes
            )
            credential.failed_attempts = 0
        await db.commit()
        raise LoginError(LOGIN_FAILED)
    if not user.is_active:
        raise LoginError(LOGIN_FAILED)
    credential.failed_attempts = 0
    credential.locked_until = None
    token = secrets.token_urlsafe(32)
    session = OfficialSession(
        id=uuid.uuid4(),
        token_hash=token_hash(token),
        user_id=user.id,
        created_at=now,
        expires_at=now + timedelta(hours=settings.official_session_hours),
    )
    db.add(session)
    await db.commit()
    return token, session


async def resolve_token(
    db: AsyncSession, token: str, now: datetime | None = None
) -> OfficialIdentity | None:
    now = now or datetime.now(tz=UTC)
    row = (
        await db.execute(
            select(OfficialSession, User, OfficialCredential, Municipality)
            .join(User, User.id == OfficialSession.user_id)
            .join(OfficialCredential, OfficialCredential.user_id == User.id)
            .outerjoin(Municipality, Municipality.id == User.municipality_id)
            .where(OfficialSession.token_hash == token_hash(token))
        )
    ).first()
    if row is None:
        return None
    session, user, credential, municipality = row
    if session.revoked_at is not None or session.expires_at <= now:
        return None
    # A password change ends every session started before it.
    if session.created_at < credential.password_changed_at:
        return None
    if not user.is_active:
        return None
    wards: list[tuple[uuid.UUID, str]] = []
    if user.role is not UserRole.CITIZEN and user.role is not UserRole.SYSTEM_ADMIN:
        wards = list(
            (
                await db.execute(
                    select(Ward.id, Ward.code)
                    .join(StaffWard, StaffWard.ward_id == Ward.id)
                    .where(StaffWard.user_id == user.id)
                )
            )
            .tuples()
            .all()
        )
    ward_ids = frozenset(ward_id for ward_id, _ in wards)
    ward_limited = bool(user.ward_limited) and user.role not in (
        UserRole.CITIZEN,
        UserRole.SYSTEM_ADMIN,
    )
    return OfficialIdentity(
        principal=Principal(
            user_id=user.id,
            role=user.role,
            municipality_id=user.municipality_id,
            external_subject=user.external_subject,
            account_created_at=user.created_at,
            ward_ids=ward_ids,
            ward_limited=ward_limited,
        ),
        session_id=session.id,
        username=credential.username,
        display_name=user.display_name,
        municipality_name=municipality.name if municipality else None,
        expires_at=session.expires_at,
        ward_codes=tuple(sorted((code for _, code in wards), key=lambda c: (len(c), c))),
        ward_limited=ward_limited,
    )


async def register_citizen(
    db: AsyncSession,
    *,
    username: str,
    password: str,
    municipality_code: str,
    display_name: str | None = None,
) -> None:
    """Create a CITIZEN account. The role is fixed here; a request can never choose it.

    Raises ``ValueError`` for a short password or unknown municipality, and
    :class:`UsernameTaken` when the username exists.
    """
    name = normalize_username(username)
    municipality = (
        (await db.execute(select(Municipality).where(Municipality.code == municipality_code)))
        .scalars()
        .first()
    )
    if municipality is None or not await is_served(db, municipality):
        raise ValueError("Unknown municipality")
    password_hash = hash_password(password)  # raises ValueError if too short
    if (
        await db.execute(select(OfficialCredential).where(OfficialCredential.username == name))
    ).first():
        raise UsernameTaken(name)
    user = User(
        id=uuid.uuid4(),
        external_subject=f"citizen:{name}",
        municipality_id=municipality.id,
        role=UserRole.CITIZEN,
        display_name=display_name,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(
        OfficialCredential(
            user_id=user.id,
            username=name,
            password_hash=password_hash,
            failed_attempts=0,
            password_changed_at=datetime.now(tz=UTC) - timedelta(seconds=1),
        )
    )
    try:
        await db.commit()
    except IntegrityError as exc:  # two sign-ups with the same name at once
        await db.rollback()
        raise UsernameTaken(name) from exc


async def revoke(db: AsyncSession, session_id: uuid.UUID) -> None:
    session = await db.get(OfficialSession, session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(tz=UTC)
        await db.commit()


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "NOT_SIGNED_IN", "message": "Sign in first."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    return authorization[7:].strip()


async def get_identity(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> OfficialIdentity:
    """The signed-in person, of any role. 401 if there is no valid session."""
    identity = await resolve_token(db, _bearer(authorization))
    if identity is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "SESSION_EXPIRED",
                "message": "Your session has ended. Sign in again.",
            },
            headers={"WWW-Authenticate": "Bearer"},
        )
    return identity


async def get_official(
    identity: OfficialIdentity = Depends(get_identity),  # noqa: B008
) -> OfficialIdentity:
    """The signed-in person, who must be municipal staff (a citizen gets 403)."""
    if identity.principal.role not in OFFICIAL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "This is for municipal staff only."},
        )
    return identity


def require_official(permission: Permission) -> Callable[..., Awaitable[OfficialIdentity]]:
    async def dependency(
        identity: OfficialIdentity = Depends(get_official),  # noqa: B008
    ) -> OfficialIdentity:
        if identity.principal.wards_missing:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NO_WARDS_DETAIL)
        if not identity.principal.can(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "FORBIDDEN",
                    "message": "Your role can't manage road updates.",
                },
            )
        if (
            identity.principal.role is not UserRole.SYSTEM_ADMIN
            and identity.principal.municipality_id is None
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "NO_MUNICIPALITY",
                    "message": "Your account isn't linked to a municipality.",
                },
            )
        return identity

    return dependency
