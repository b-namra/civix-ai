"""``GET /staff/events``: a live stream of incident changes and official closures.

Server-Sent Events for staff (viewer and up), limited to their municipality (an
administrator with none sees all) and, if asked, to one ward or a bounding box.
Events: ``incident.created``, ``incident.reported`` (another report joined),
``incident.status``, ``incident.merged``, ``incident.closed`` (resolved or rejected),
``incident.updated`` (anything else), and ``closure.created``, ``closure.edited``,
``closure.ended_early``, ``closure.extended``. Reconnect with ``Last-Event-ID`` to
carry on where the stream stopped. ``GET /staff/events/recent`` gives the same events
as JSON, for a client that polls.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.live import sse
from app.domain.core_models import Ward
from app.infrastructure.database import get_db, get_session_factory
from app.security.rbac import NO_WARDS_DETAIL, Permission, Principal, staff_only
from app.security.sessions import resolve_token
from app.security.ward_scope import require_ward
from app.staff import events

router = APIRouter(tags=["staff-events"])

POLL_SECONDS = 2.0
KEEP_ALIVE_SECONDS = 15.0
#: How often an open stream checks that its sign-in still holds (and the account's
#: wards haven't changed); a stream otherwise runs up to an hour.
RECHECK_SECONDS = 60.0
#: Open streams per account in this API process; each one polls the database.
MAX_STREAMS_PER_ACCOUNT = 3
_open_streams: Counter[uuid.UUID] = Counter()


def get_stream_factory() -> Callable[[], Any]:
    """Sessions for the stream's polls (tests override it)."""
    return get_session_factory()


@staff_only
async def _staff(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> Principal:
    token = (
        authorization[7:].strip()
        if authorization and authorization[:7].lower() == "bearer "
        else ""
    )
    identity = await resolve_token(db, token) if token else None
    if identity is None:
        raise HTTPException(
            401,
            detail={"code": "SESSION_EXPIRED", "message": "Your session has ended. Sign in again."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if identity.principal.wards_missing:
        raise HTTPException(status_code=403, detail=NO_WARDS_DETAIL)
    if not identity.principal.can(Permission.VIEW_INTERNAL_OBSERVATIONS):
        raise HTTPException(status_code=403, detail="Staff only")
    return identity.principal


async def _scope(
    db: AsyncSession, principal: Principal, ward: str | None, bbox: str | None
) -> events.Scope:
    scope = events.Scope(principal.municipality_id, ward_ids=principal.ward_ids)
    if ward:
        query = select(Ward).where(Ward.code == ward)
        if principal.municipality_id is not None:
            query = query.where(Ward.municipality_id == principal.municipality_id)
        scope.ward = (await db.scalars(query)).first()
        if scope.ward is None:
            raise HTTPException(status_code=404, detail="Unknown ward")
        require_ward(principal, scope.ward)
    elif bbox:
        try:
            west, south, east, north = (float(part) for part in bbox.split(","))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="bbox is west,south,east,north") from exc
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise HTTPException(status_code=422, detail="bbox is west,south,east,north")
        scope.bbox = (west, south, east, north)
    return scope


@router.get("/staff/events")
async def staff_events(
    request: Request,
    ward: str | None = Query(default=None, max_length=64),
    bbox: str | None = Query(default=None, max_length=100),
    max_seconds: int = Query(default=3600, ge=1, le=3600),
    last_event_id: str | None = Header(default=None, max_length=64),
    authorization: str | None = Header(default=None),
    principal: Principal = Depends(_staff),
    db: AsyncSession = Depends(get_db),
    factory: Callable[[], Any] = Depends(get_stream_factory),
) -> StreamingResponse:
    if _open_streams[principal.user_id] >= MAX_STREAMS_PER_ACCOUNT:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "TOO_MANY_STREAMS",
                "message": f"At most {MAX_STREAMS_PER_ACCOUNT} open streams per account.",
            },
        )
    scope = await _scope(db, principal, ward, bbox)
    await db.rollback()  # hold no connection for the whole stream
    cursor = events.Cursor.parse(last_event_id, datetime.now(UTC))
    loop = asyncio.get_running_loop()
    stop_at = loop.time() + max_seconds
    token = (authorization or "")[7:].strip()

    async def still_allowed() -> bool:
        async with factory() as session:
            identity = await resolve_token(session, token)
        return (
            identity is not None
            and identity.principal.role is principal.role
            and identity.principal.municipality_id == principal.municipality_id
            and identity.principal.ward_ids == principal.ward_ids
            and identity.principal.ward_limited == principal.ward_limited
        )

    async def stream() -> AsyncIterator[str]:
        _open_streams[principal.user_id] += 1
        try:
            async for chunk in _events():
                yield chunk
        finally:
            _open_streams[principal.user_id] -= 1
            if _open_streams[principal.user_id] <= 0:
                del _open_streams[principal.user_id]

    async def _events() -> AsyncIterator[str]:
        yield "retry: 3000\n\n"
        yield sse("ready", {"cursor": cursor.token}, cursor.token)
        quiet_since = checked_at = loop.time()
        while loop.time() < stop_at:
            if loop.time() - checked_at >= RECHECK_SECONDS:
                checked_at = loop.time()
                if not await still_allowed():
                    yield sse("ended", {"reason": "SIGN_IN_CHANGED"})
                    return
            async with factory() as session:
                found = await events.poll(session, scope, cursor)
            for name, payload in found:
                yield sse(name, payload, cursor.token)
            if found:
                quiet_since = loop.time()
            elif loop.time() - quiet_since >= KEEP_ALIVE_SECONDS:
                if await request.is_disconnected():
                    return
                yield ": keep-alive\n\n"
                quiet_since = loop.time()
            await asyncio.sleep(min(POLL_SECONDS, max(0.0, stop_at - loop.time())))

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/staff/events/recent")
async def recent_staff_events(
    after: str | None = Query(default=None, max_length=64, description="A cursor from before"),
    ward: str | None = Query(default=None, max_length=64),
    bbox: str | None = Query(default=None, max_length=100),
    principal: Principal = Depends(_staff),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """The same events as JSON. Without ``after``, the last 15 minutes."""
    scope = await _scope(db, principal, ward, bbox)
    now = datetime.now(UTC)
    cursor = events.Cursor.parse(after, now)
    if after is None:
        cursor.since = now - events.LOOKBACK * 30
    found = await events.poll(db, scope, cursor, lookback=timedelta(0))
    return {
        "cursor": cursor.token,
        "events": [{"event": name, "data": payload} for name, payload in found],
    }


__all__ = ["router"]
