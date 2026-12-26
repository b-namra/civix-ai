"""Export a citizen's data, and erase their account.

Erasing keeps what the city still needs and removes what points to the person:

* their reports stay, so incident counts and history don't change, but lose the
  link to them, the description, the client id and the raw request;
* a photo they sent is deleted (row and stored files) unless an incident that is not
  dismissed still uses it as evidence; photo rows carry no uploader, so a kept photo
  no longer points to them once the report is unlinked. What the app recorded about
  the photo (how, when and where it was taken) lives on the same link row, so it goes
  with a deleted photo and stays with a kept one;
* their road reports (append-only) lose the reporter, account age, network and
  device hashes, note and media reference (migration 0016 allows exactly that);
* subscriptions, alerts, phones, saved places, settings, sign-in and sessions go;
* the user row stays as an inactive tombstone with no name or contact, because staff
  records (audit, reviews) may refer to the id. An audit entry records the erasure
  with counts only.

Only a citizen account can erase itself; staff accounts are handled by an admin.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update

from app.account.models import SavedPlace, UserPreferences
from app.alerts.models import AlertSubscription, PushDevice, UserAlert
from app.domain.core_models import AuditLog, MediaAsset, ObservationMedia, User
from app.domain.enums import IncidentStatus
from app.domain.models import Incident, Observation, OfficialCredential, OfficialSession
from app.infrastructure.config import settings
from app.photoai.models import PhotoAssessment
from app.roadevidence.models import RoadEvidenceItem

logger = logging.getLogger(__name__)

DeleteObject = Callable[[str], None]


def s3_delete() -> DeleteObject:
    """Delete a stored object from the private bucket (the photo store)."""
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
    )

    def remove(key: str) -> None:
        for bucket in (settings.s3_bucket_private, settings.s3_bucket_public):
            client.delete_object(Bucket=bucket, Key=key)

    return remove


async def export(db: Any, user: User) -> dict[str, Any]:
    """Everything the service keeps about the person, in one JSON document."""
    prefs = await db.get(UserPreferences, user.id)
    places = (await db.execute(select(SavedPlace).where(SavedPlace.user_id == user.id))).scalars()
    subs = (
        await db.execute(select(AlertSubscription).where(AlertSubscription.user_id == user.id))
    ).scalars()
    alerts = (
        await db.execute(
            select(UserAlert)
            .where(UserAlert.user_id == user.id)
            .order_by(UserAlert.created_at.desc())
            .limit(500)
        )
    ).scalars()
    devices = (await db.execute(select(PushDevice).where(PushDevice.user_id == user.id))).scalars()
    reports = list(
        (
            await db.execute(
                select(Observation)
                .where(Observation.submitting_user_id == user.id)
                .order_by(Observation.received_at.desc())
            )
        ).scalars()
    )
    from app.photocapture.capture import full_view, wards_by_id

    links = list(
        (
            await db.execute(
                select(ObservationMedia)
                .where(ObservationMedia.observation_id.in_([o.id for o in reports]))
                .order_by(ObservationMedia.position)
            )
        ).scalars()
    )
    wards = await wards_by_id(db, [link.capture_ward_id for link in links])
    photos: dict[Any, list[dict[str, Any]]] = {}
    for link in links:
        photos.setdefault(link.observation_id, []).append(
            {"media_asset_id": str(link.media_asset_id), "capture": full_view(link, wards)}
        )
    from geoalchemy2.shape import to_shape

    def point(value: Any) -> dict[str, float] | None:
        if value is None:
            return None
        shape = to_shape(value)
        return {"lat": shape.y, "lon": shape.x}

    from app.account.preferences import view

    return {
        "exported_at": datetime.now(UTC),
        "account": {
            "id": str(user.id),
            "role": user.role.value,
            "display_name": user.display_name,
            "created_at": user.created_at,
        },
        "notification_settings": view(prefs),
        "saved_places": [
            {"name": p.name, "kind": p.kind, "lat": p.latitude, "lon": p.longitude} for p in places
        ],
        "alert_subscriptions": [
            {"id": str(s.id), "kind": s.kind, "name": s.name, "created_at": s.created_at}
            for s in subs
        ],
        "alerts": [
            {"kind": a.kind, "title": a.title_en, "created_at": a.created_at} for a in alerts
        ],
        "phones": [{"platform": d.platform, "token_ends": d.token[-4:]} for d in devices],
        "reports": [
            {
                "id": str(o.id),
                "category": o.submitter_category.value if o.submitter_category else None,
                "description": o.description,
                "location": point(o.location),
                "observed_at": o.observed_at,
                "received_at": o.received_at,
                "incident_id": str(o.incident_id) if o.incident_id else None,
                "photos": photos.get(o.id, []),
            }
            for o in reports
        ],
    }


async def erase(
    db: Any, user: User, *, delete_object: DeleteObject | None = None
) -> dict[str, int]:
    """Erase the account as described above. The caller commits."""
    counts: dict[str, int] = {}
    reports = list(
        (
            await db.execute(select(Observation).where(Observation.submitting_user_id == user.id))
        ).scalars()
    )
    report_ids = [o.id for o in reports]
    kept_photos = deleted_photos = 0
    if report_ids:
        rows = (
            await db.execute(
                select(ObservationMedia, MediaAsset, Incident.status)
                .join(MediaAsset, MediaAsset.id == ObservationMedia.media_asset_id)
                .join(Observation, Observation.id == ObservationMedia.observation_id)
                .outerjoin(Incident, Incident.id == Observation.incident_id)
                .where(ObservationMedia.observation_id.in_(report_ids))
            )
        ).all()
        for link, asset, incident_status in rows:
            if incident_status is not None and incident_status is not IncidentStatus.DISMISSED:
                kept_photos += 1  # evidence for a live incident
                continue
            keys = [
                k
                for k in (
                    asset.storage_key,
                    asset.original_storage_key,
                    asset.public_storage_key,
                    asset.thumbnail_storage_key,
                )
                if k
            ]
            await db.execute(
                delete(ObservationMedia).where(
                    ObservationMedia.observation_id == link.observation_id,
                    ObservationMedia.media_asset_id == asset.id,
                )
            )
            await db.execute(
                delete(PhotoAssessment).where(PhotoAssessment.media_asset_id == asset.id)
            )
            await db.execute(delete(MediaAsset).where(MediaAsset.id == asset.id))
            for key in keys:
                try:
                    (delete_object or s3_delete())(key)
                except Exception:  # a missing object is fine; the row is gone
                    logger.warning("Could not delete stored object %s", key, exc_info=True)
            deleted_photos += 1
        await db.execute(
            update(Observation)
            .where(Observation.id.in_(report_ids))
            .values(
                submitting_user_id=None,
                description=None,
                raw_payload=None,
                source_provider_id=None,
                provenance={"kind": "CITIZEN_SUBMISSION", "reporter": "erased"},
            )
        )
    counts["reports_anonymised"] = len(report_ids)
    counts["photos_deleted"] = deleted_photos
    counts["photos_kept_as_evidence"] = kept_photos
    road = await db.execute(
        update(RoadEvidenceItem)
        .where(RoadEvidenceItem.reporter_user_id == user.id)
        .values(
            reporter_user_id=None,
            reporter_since=None,
            source_hash=None,
            device_hash=None,
            notes=None,
            media_reference=None,
        )
    )
    counts["road_reports_anonymised"] = road.rowcount or 0
    for model, label in (
        (UserAlert, "alerts"),
        (AlertSubscription, "subscriptions"),
        (PushDevice, "phones"),
        (SavedPlace, "saved_places"),
        (UserPreferences, "settings"),
        (OfficialSession, "sessions"),
        (OfficialCredential, "sign_in"),
    ):
        result = await db.execute(delete(model).where(model.user_id == user.id))
        counts[label] = result.rowcount or 0
    user.external_subject = f"erased:{uuid.uuid4()}"
    user.display_name = None
    user.email_hash = None
    user.is_active = False
    user.municipality_id = None
    db.add(
        AuditLog(
            actor_user_id=None,
            action="account.erase",
            resource_type="user",
            resource_id=str(user.id),
            new_value=counts,
            reason="Erased at the person's own request",
        )
    )
    await db.flush()
    return counts
