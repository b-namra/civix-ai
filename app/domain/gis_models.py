"""Phase 1 GIS domain models.

All geographic entities use PostGIS Geometry columns with SRID 4326 and
standard JSONB metadata. Models inherit from :class:`app.domain.base.Base` so
they participate in the same metadata registry as Phase 0A tables.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.base import Base

SRID_WGS84 = 4326


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class RoadSegment(Base):
    """A linear road segment derived from OpenStreetMap ways."""

    __tablename__ = "road_segments"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    osm_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    road_class: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    geometry: Mapped[object | None] = mapped_column(
        Geometry("LINESTRING", srid=SRID_WGS84), nullable=True
    )
    osm_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_road_segments_geometry", "geometry", postgresql_using="gist"),)


class AdministrativeBoundary(Base):
    """An administrative boundary (ward, municipality or district)."""

    __tablename__ = "administrative_boundaries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    osm_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    boundary_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    admin_level: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("administrative_boundaries.id", ondelete="SET NULL"), nullable=True, index=True
    )
    geometry: Mapped[object | None] = mapped_column(
        Geometry("POLYGON", srid=SRID_WGS84), nullable=True
    )
    osm_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_administrative_boundaries_geometry", "geometry", postgresql_using="gist"),
    )


class CriticalFacility(Base):
    """A point-of-interest critical facility (hospital, school, government, ...)."""

    __tablename__ = "critical_facilities"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    osm_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    facility_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    geometry: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    osm_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_critical_facilities_geometry", "geometry", postgresql_using="gist"),
    )


class PointOfInterest(Base):
    """A generic point of interest (shop, tourism, amenity, ...)."""

    __tablename__ = "points_of_interest"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    osm_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    poi_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    geometry: Mapped[object | None] = mapped_column(
        Geometry("POINT", srid=SRID_WGS84), nullable=True
    )
    osm_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_points_of_interest_geometry", "geometry", postgresql_using="gist"),)


class Waterway(Base):
    """An OSM river, stream, canal or drain used as geographic context."""

    __tablename__ = "waterways"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    osm_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    waterway_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    geometry: Mapped[object | None] = mapped_column(
        Geometry("GEOMETRY", srid=SRID_WGS84), nullable=True
    )
    osm_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (Index("ix_waterways_geometry", "geometry", postgresql_using="gist"),)


class GISContextSnapshot(Base):
    """Persisted GIS context features for an incident."""

    __tablename__ = "gis_context_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ward_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    road_class: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    hospital_distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    school_distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    critical_facility_count_500m: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    historical_incident_count_100m_12m: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    facility_count_500m: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    dataset_version: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


__all__ = [
    "RoadSegment",
    "AdministrativeBoundary",
    "CriticalFacility",
    "PointOfInterest",
    "Waterway",
    "GISContextSnapshot",
    "SRID_WGS84",
]
