"""Turn one saved observation into incident evidence.

Runs inside the caller's transaction and never commits. Incidents created here
keep the default ``PRIVATE_REVIEW`` visibility: publishing is a human action.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from geoalchemy2 import Geography
from geoalchemy2.shape import to_shape
from sqlalchemy import cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.fusion import (
    FusionCandidate,
    FusionResult,
    FusionThresholds,
    evaluate_fusion,
    get_matcher,
)
from app.application.incident_assessment import Assessment, AssessmentInputs, assess
from app.application.photo_analysis import NoPhotoAnalyser, PhotoAnalyser
from app.application.review_policy import ConsequenceAwareReviewPolicy
from app.domain.core_models import AIAnalysis, IncidentObservation, MediaAsset, ObservationMedia
from app.domain.enums import FusionDecision, IncidentCategory, IncidentStatus
from app.domain.gis_models import RoadSegment
from app.domain.models import Incident, IncidentEvent, Observation

logger = logging.getLogger(__name__)

ROAD_SNAP_DISTANCE_M = 25.0
MERGE_REVIEW = "MERGE_REVIEW"
#: How many of an incident's latest report descriptions the text matcher compares with.
INCIDENT_TEXT_REPORTS = 3
_ACTOR = "report-pipeline"


async def process_observation(
    session: AsyncSession,
    observation_id: uuid.UUID,
    *,
    analyser: PhotoAnalyser | None = None,
) -> uuid.UUID:
    """Attach the observation to an incident (new or existing) and return its id.

    Calling it again for the same observation changes nothing.
    """
    observation = await session.get(Observation, observation_id)
    if observation is None:
        raise LookupError(f"Observation {observation_id} does not exist")
    if observation.municipality_id is None:
        raise ValueError("Observation has no municipality")
    if observation.location is None or observation.observed_at is None:
        raise ValueError("Observation has no location or observation time")

    # One report at a time per municipality, so that two workers handling
    # reports of the same problem cannot both create an incident.
    await lock_municipality(session, observation.municipality_id)
    await session.refresh(observation)
    if observation.incident_id is not None:
        return observation.incident_id

    road = await _nearest_road(session, observation)
    photo = await _analyse_photos(session, observation, analyser or NoPhotoAnalyser())

    matches = await _match_candidates(session, observation, road)
    same = [match for match in matches if match[1].decision is FusionDecision.SAME_INCIDENT]
    possible = [match for match in matches if match[1].decision is FusionDecision.POSSIBLE_MATCH]

    if len(same) == 1:
        incident, result = same[0]
        outcome, decision, reasons = "ATTACHED", FusionDecision.SAME_INCIDENT, list(result.reasons)
        observation.incident_id = incident.id
        incident.observation_count += 1
        incident.first_seen_at = min(
            incident.first_seen_at or observation.observed_at, observation.observed_at
        )
        incident.last_seen_at = max(
            incident.last_seen_at or observation.observed_at, observation.observed_at
        )
        incident.road_segment_id = incident.road_segment_id or (road.id if road else None)
        score: float | None = result.score
        event_type = "observation_attached"
    else:
        ambiguous = same + possible
        if ambiguous:
            outcome, decision = "NEW_PENDING_MERGE_REVIEW", FusionDecision.POSSIBLE_MATCH
            reasons = (
                ["several_incidents_match"] if len(same) > 1 else list(ambiguous[0][1].reasons)
            )
            score, event_type = ambiguous[0][1].score, "merge_review_required"
        else:
            outcome, decision = "NEW", FusionDecision.NEW_INCIDENT
            reasons = list(matches[0][1].reasons) if matches else ["no_nearby_recent_incident"]
            score, event_type = (matches[0][1].score if matches else None), "incident_created"
        incident = Incident(
            id=uuid.uuid4(),
            municipality_id=observation.municipality_id,
            canonical_category=observation.event_category or IncidentCategory.OTHER,
            location=observation.location,
            status=IncidentStatus.UNVERIFIED,
            first_seen_at=observation.observed_at,
            last_seen_at=observation.observed_at,
            observation_count=1,
            road_segment_id=road.id if road else None,
            operational_status=MERGE_REVIEW if ambiguous else None,
        )
        session.add(incident)
        await session.flush()
        observation.incident_id = incident.id

    assessment = _apply_assessment(incident, road)
    explanation: dict[str, Any] = {
        "outcome": outcome,
        "score": score,
        "signal_count": matches[0][1].factors["signal_count"] if matches else 0,
        "reasons": reasons,
        "category_known": observation.event_category is not None,
        "candidates": [
            {
                "incident_id": str(candidate.id),
                "decision": result.decision.value,
                "score": result.score,
                "reasons": list(result.reasons),
                "factors": result.factors,
            }
            for candidate, result in matches[:5]
        ],
        "photo_analysis": photo,
        "assessment": assessment.record,
    }
    session.add(
        IncidentObservation(
            incident_id=incident.id,
            observation_id=observation.id,
            fusion_decision=decision,
            fusion_score=score,
            score_version=FusionThresholds().version,
            explanation=explanation,
        )
    )
    session.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type=event_type,
            new_state=incident.status.value,
            actor=_ACTOR,
            explanation=", ".join(reasons),
            event_metadata={"observation_id": str(observation.id), **explanation},
        )
    )
    await session.flush()
    return incident.id


async def lock_municipality(session: AsyncSession, municipality_id: uuid.UUID) -> None:
    """Hold, until commit, the right to change which reports belong to which incident."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"fusion:{municipality_id}"},
    )


def _geography(observation: Observation) -> Any:
    here = to_shape(observation.location)
    return cast(func.ST_SetSRID(func.ST_MakePoint(here.x, here.y), 4326), Geography)


async def _nearest_road(session: AsyncSession, observation: Observation) -> RoadSegment | None:
    """Closest imported road within snapping distance; ``None`` means unknown."""
    point = _geography(observation)
    geometry = cast(RoadSegment.geometry, Geography)
    result = await session.execute(
        select(RoadSegment)
        .where(func.ST_DWithin(geometry, point, ROAD_SNAP_DISTANCE_M))
        .order_by(func.ST_Distance(geometry, point), RoadSegment.id)
        .limit(1)
    )
    return result.scalars().first()


async def _match_candidates(
    session: AsyncSession, observation: Observation, road: RoadSegment | None
) -> list[tuple[Incident, FusionResult]]:
    """Run the fusion rules against nearby, recent, open incidents, best first."""
    config = FusionThresholds()
    window = timedelta(hours=config.max_time_hours)
    seen_at = observation.observed_at
    result = await session.execute(
        select(Incident)
        .where(
            Incident.municipality_id == observation.municipality_id,
            Incident.status.not_in([IncidentStatus.RESOLVED, IncidentStatus.DISMISSED]),
            func.ST_DWithin(
                cast(Incident.location, Geography),
                _geography(observation),
                config.max_distance_m,
            ),
            Incident.first_seen_at <= seen_at + window,
            Incident.last_seen_at >= seen_at - window,
        )
        .order_by(Incident.id)
        .with_for_update()
    )
    here = to_shape(observation.location)
    # Report text is only read when a learned matcher is configured.
    wants_text = get_matcher() is not None
    report = FusionCandidate(
        category=observation.event_category,
        latitude=here.y,
        longitude=here.x,
        observed_at=seen_at,
        road_segment_id=str(road.id) if road else None,
        text=observation.description if wants_text else None,
    )
    matches = []
    for incident in result.scalars().all():
        there = to_shape(incident.location)
        candidate = FusionCandidate(
            text=await _incident_text(session, incident.id) if wants_text else None,
            category=incident.canonical_category,
            latitude=there.y,
            longitude=there.x,
            # Nearest moment at which the incident was already being reported.
            observed_at=min(max(seen_at, incident.first_seen_at), incident.last_seen_at),
            road_segment_id=str(incident.road_segment_id) if incident.road_segment_id else None,
        )
        high_impact = (
            incident.canonical_category in ConsequenceAwareReviewPolicy.high_consequence_categories
        )
        matches.append((incident, evaluate_fusion(report, candidate, high_impact=high_impact)))
    rank = {
        FusionDecision.SAME_INCIDENT: 0,
        FusionDecision.POSSIBLE_MATCH: 1,
        FusionDecision.NEW_INCIDENT: 2,
    }
    matches.sort(key=lambda match: (rank[match[1].decision], -match[1].score))
    return matches


async def _analyse_photos(
    session: AsyncSession, observation: Observation, analyser: PhotoAnalyser
) -> dict[str, Any]:
    """Run the photo plug-in. A model failure must not lose the report."""
    result = await session.execute(
        select(MediaAsset)
        .join(ObservationMedia, ObservationMedia.media_asset_id == MediaAsset.id)
        .where(ObservationMedia.observation_id == observation.id)
        .order_by(ObservationMedia.position)
    )
    media = list(result.scalars().all())
    if not media:
        return {"status": "NOT_ANALYSED", "reason": "no_media"}
    try:
        analysis = await analyser.analyse(media)
    except Exception as exc:
        logger.exception("Photo analysis failed for observation %s", observation.id)
        return {"status": "NOT_ANALYSED", "reason": f"analyser_error: {type(exc).__name__}"}
    if analysis is None:
        return {"status": "NOT_ANALYSED", "reason": "no_model_result"}
    session.add(
        AIAnalysis(
            observation_id=observation.id,
            evidence_kind=analysis.evidence_kind,
            predicted_class=analysis.predicted_class,
            confidence=analysis.confidence,
            detections=[item.model_dump(mode="json") for item in analysis.detections],
            visual_severity=analysis.visual_severity,
            road_coverage_estimate=analysis.road_coverage_estimate,
            accessibility_effect=analysis.apparent_accessibility_effect,
            damage_extent=analysis.damage_extent,
            image_quality=analysis.image_quality,
            uncertainty=analysis.uncertainty,
            model_version=analysis.model_version,
            input_media_hash=analysis.input_media_hash,
            inferred_at=analysis.inference_timestamp,
        )
    )
    return {"status": "ANALYSED", "model_version": analysis.model_version}


async def _incident_text(session: AsyncSession, incident_id: Any) -> str | None:
    """What the incident's latest reports said, for the learned matcher."""
    rows = await session.execute(
        select(Observation.description)
        .where(Observation.incident_id == incident_id, Observation.description.is_not(None))
        .order_by(Observation.observed_at.desc())
        .limit(INCIDENT_TEXT_REPORTS)
    )
    texts = [t.strip() for t in rows.scalars().all() if t and t.strip()]
    return " ".join(texts) or None


def _apply_assessment(incident: Incident, road: RoadSegment | None) -> Assessment:
    """Refresh derived scores. Severity and confidence are never overwritten."""
    assessment = assess(
        AssessmentInputs(
            category=incident.canonical_category,
            observation_count=incident.observation_count,
            severity=incident.severity_score,
            confidence=incident.confidence,
            road_class=road.road_class if road else None,
        )
    )
    # Keep values a human set; only fill what the rules can actually compute.
    if assessment.impact_score is not None:
        incident.impact_score = assessment.impact_score
    if assessment.priority_score is not None:
        incident.priority_score = assessment.priority_score
    return assessment


__all__ = [
    "MERGE_REVIEW",
    "ROAD_SNAP_DISTANCE_M",
    "lock_municipality",
    "process_observation",
]
