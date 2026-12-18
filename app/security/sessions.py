"""One login for the whole API: officials, citizens and the mobile app.

How it works
------------
1. ``POST /auth/login`` checks the username and password. After
   ``login_max_failures`` wrong passwords in a row the account is locked for
   ``login_lockout_minutes``. Every failure gets the same message, so the
   response never says whether the username exists.
2. On success the server makes a random 256-bit token, stores only its SHA-256
   hash in ``account_sessions`` with an expiry time, and returns the token
   once. Web pages and the mobile app both send it back as
   ``Authorization: Bearer <token>``. There is no other way to sign in: the
   old identity-proxy headers are gone.
3. Each protected request hashes the token, looks it up, and checks it isn't
   expired or revoked and that the user is still active. The role and
   municipality come from the ``users`` row, never from the request.
4. Officials' sessions last ``official_session_hours``; citizens' last
   ``citizen_session_days`` (the phone stays signed in). Logout revokes the
   session.
5. Citizens can sign up with ``POST /auth/register``; that only ever makes a
   ``CITIZEN`` account. Official accounts come from an administrator.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.core_models import Municipality, User
from app.domain.enums import UserRole
from app.domain.models import AccountCredential, AccountSession
from app.infrastructure.config import settings
from app.infrastructure.database import get_db
from app.security.passwords import DUMMY_HASH, hash_password, verify_password
from app.security.rbac import Permission, Principal

LOGIN_FAILED = "Wrong username or password, or the account is locked. Try again later."
OFFICIAL_ROLES = frozenset(UserRole) - {UserRole.CITIZEN}
CLIENTS = frozenset({"WEB", "MOBILE"})


class LoginError(Exception):
    pass


class RegistrationError(Exception):
    pass


@dataclass(frozen=True)
class AccountIdentity:
    principal: Principal
    session_id: uuid.UUID
    username: str
    display_name: str | None
    municipality_name: str | None
    expires_at: datetime
    client: str = "WEB"

    @property
    def is_official(self) -> bool:
        return self.principal.role in OFFICIAL_ROLES


#: Older name, kept so existing imports keep working.
OfficialIdentity = AccountIdentity


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_username(username: str) -> str:
    return username.strip().lower()


def session_length(role: UserRole) -> timedelta:
    if role in OFFICIAL_ROLES:
        return timedelta(hours=settings.official_session_hours)
    return timedelta(days=settings.citizen_session_days)


async def _start_session(
    db: AsyncSession, user: User, client: str, now: datetime
) -> tuple[str, AccountSession]:
    token = secrets.token_urlsafe(32)
    session = AccountSession(
        id=uuid.uuid4(),
        token_hash=token_hash(token),
        user_id=user.id,
        created_at=now,
        expires_at=now + session_length(user.role),
        client=client,
    )
    db.add(session)
    await db.commit()
    return token, session


async def login(
    db: AsyncSession,
    username: str,
    password: str,
    now: datetime | None = None,
    *,
    client: str = "WEB",
    roles: Collection[UserRole] | None = None,
) -> tuple[str, AccountSession]:
    """Return ``(token, session)`` or raise :class:`LoginError` with one generic message.

    ``roles`` limits who may sign in through this door (the official screen
    passes the official roles); the same session then works on every endpoint.
    """
    if client not in CLIENTS:
        raise LoginError(LOGIN_FAILED)
    now = now or datetime.now(tz=UTC)
    row = (
        await db.execute(
            select(AccountCredential, User)
            .join(User, User.id == AccountCredential.user_id)
            .where(AccountCredential.username == normalize_username(username))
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
        if credential.failed_attempts >= settings.login_max_failures:
            credential.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            credential.failed_attempts = 0
        await db.commit()
        raise LoginError(LOGIN_FAILED)
    if not user.is_active or (roles is not None and user.role not in roles):
        raise LoginError(LOGIN_FAILED)
    credential.failed_attempts = 0
    credential.locked_until = None
    return await _start_session(db, user, client, now)


async def register_citizen(
    db: AsyncSession,
    username: str,
    password: str,
    display_name: str | None = None,
    *,
    client: str = "WEB",
    now: datetime | None = None,
) -> tuple[str, AccountSession]:
    """Make a ``CITIZEN`` account and sign it in. Never makes any other role."""
    if not settings.allow_citizen_signup:
        raise RegistrationError("Sign-up is turned off on this server.")
    if client not in CLIENTS:
        raise RegistrationError("Unknown client.")
    name = normalize_username(username)
    if not name or len(name) > 64:
        raise RegistrationError("Usernames need 1 to 64 characters.")
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise RegistrationError(str(exc)) from exc
    taken = (
        await db.execute(
            select(AccountCredential.user_id).where(AccountCredential.username == name)
        )
    ).first()
    if taken is not None:
        raise RegistrationError("That username is taken.")
    now = now or datetime.now(tz=UTC)
    user = User(
        id=uuid.uuid4(),
        external_subject=f"local:{uuid.uuid4()}",
        municipality_id=None,
        role=UserRole.CITIZEN,
        display_name=display_name or name,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(AccountCredential(user_id=user.id, username=name, password_hash=password_hash))
    await db.flush()
    return await _start_session(db, user, client, now)


async def resolve_token(
    db: AsyncSession, token: str, now: datetime | None = None
) -> AccountIdentity | None:
    now = now or datetime.now(tz=UTC)
    row = (
        await db.execute(
            select(AccountSession, User, AccountCredential, Municipality)
            .join(User, User.id == AccountSession.user_id)
            .join(AccountCredential, AccountCredential.user_id == User.id)
            .outerjoin(Municipality, Municipality.id == User.municipality_id)
            .where(AccountSession.token_hash == token_hash(token))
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
    return AccountIdentity(
        principal=Principal(
            user_id=user.id,
            role=user.role,
            municipality_id=user.municipality_id,
            external_subject=user.external_subject,
        ),
        session_id=session.id,
        username=credential.username,
        display_name=user.display_name,
        municipality_name=municipality.name if municipality else None,
        expires_at=session.expires_at,
        client=session.client,
    )


async def revoke(db: AsyncSession, session_id: uuid.UUID) -> None:
    session = await db.get(AccountSession, session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = datetime.now(tz=UTC)
        await db.commit()


def _not_signed_in() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "NOT_SIGNED_IN", "message": "Sign in first."},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _expired() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "SESSION_EXPIRED", "message": "Your session has ended. Sign in again."},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    if not authorization.lower().startswith("bearer ") or not authorization[7:].strip():
        raise _not_signed_in()
    return authorization[7:].strip()


async def get_optional_account(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> AccountIdentity | None:
    """The signed-in user, or ``None`` when no ``Authorization`` header was sent.

    A header that is present but wrong or expired is an error, never anonymous:
    otherwise a stale token would silently downgrade to an anonymous request.
    """
    token = _bearer(authorization)
    if token is None:
        return None
    identity = await resolve_token(db, token)
    if identity is None:
        raise _expired()
    return identity


async def get_account(
    identity: AccountIdentity | None = Depends(get_optional_account),  # noqa: B008
) -> AccountIdentity:
    if identity is None:
        raise _not_signed_in()
    return identity


async def get_official(
    identity: AccountIdentity = Depends(get_account),  # noqa: B008
) -> AccountIdentity:
    if not identity.is_official:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "This needs an official account."},
        )
    return identity


def require_official(permission: Permission) -> Callable[..., Awaitable[AccountIdentity]]:
    async def dependency(
        identity: AccountIdentity = Depends(get_official),  # noqa: B008
    ) -> AccountIdentity:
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
