"""Criticality context feature extraction (Phase 1).

Extracts normalized, database-side geographic features for a point. Does not
assign priority weights or scores — those belong to a downstream scoring layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class ContextFeatures:
    """Normalized context features for a geographic point."""

    ward_id: str | None = None
    road_class: str | None = None
    hospital_distance_m: float | None = None
    school_distance_m: float | None = None
    critical_facility_count_500m: int = 0
    historical_incident_count_100m_12m: int = 0
    facility_count_500m: int = 0


async def _scalar(stmt: Any, session: AsyncSession, params: dict[str, Any]) -> Any:
    try:
        result = await session.execute(stmt, params)
        row = result.first()
        if row is not None:
            return row[0]
    except Exception:
        pass
    return None


async def extract_context_features(
    session: AsyncSession, lat: float, lon: float
) -> ContextFeatures:
    """Compute all context features for ``(lat, lon)`` using PostGIS queries."""
    point_expr = "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)"
    features = ContextFeatures()

    features.road_class = await _scalar(
        text(
            f"""
            SELECT road_class
            FROM road_segments
            ORDER BY geometry <-> {point_expr}::geography
            LIMIT 1
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )

    hospital_dist = await _scalar(
        text(
            f"""
            SELECT ST_Distance(geometry, {point_expr}::geography) AS distance_m
            FROM critical_facilities
            WHERE facility_type = 'hospital'
            ORDER BY geometry <-> {point_expr}::geography
            LIMIT 1
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )
    if hospital_dist is not None:
        features.hospital_distance_m = float(hospital_dist)

    school_dist = await _scalar(
        text(
            f"""
            SELECT ST_Distance(geometry, {point_expr}::geography) AS distance_m
            FROM critical_facilities
            WHERE facility_type = 'school'
            ORDER BY geometry <-> {point_expr}::geography
            LIMIT 1
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )
    if school_dist is not None:
        features.school_distance_m = float(school_dist)

    critical_count = await _scalar(
        text(
            f"""
            SELECT COUNT(*)
            FROM critical_facilities
            WHERE ST_DWithin(geometry, {point_expr}::geography, 500)
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )
    if critical_count is not None:
        features.critical_facility_count_500m = int(critical_count)

    facility_count = await _scalar(
        text(
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT geometry FROM critical_facilities
                UNION ALL
                SELECT geometry FROM points_of_interest
            ) AS facilities
            WHERE ST_DWithin(geometry, {point_expr}::geography, 500)
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )
    if facility_count is not None:
        features.facility_count_500m = int(facility_count)

    features.ward_id = await _scalar(
        text(
            f"""
            SELECT name
            FROM administrative_boundaries
            WHERE boundary_type = 'ward'
              AND ST_Contains(geometry, {point_expr})
            LIMIT 1
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )

    incident_count = await _scalar(
        text(
            f"""
            SELECT COUNT(*)
            FROM incidents
            WHERE location IS NOT NULL
              AND ST_DWithin(location, {point_expr}::geography, 100)
              AND created_at >= NOW() - INTERVAL '12 months'
            """
        ),
        session,
        {"lon": lon, "lat": lat},
    )
    if incident_count is not None:
        features.historical_incident_count_100m_12m = int(incident_count)

    return features


__all__ = ["ContextFeatures", "extract_context_features"]
