"""Write an imported road network into PostGIS in one all-or-nothing transaction.

The importer replaces the routing graph wholesale, but keeps ``road_segments``
rows for stretches that still exist so that incidents linked to a road keep
their link after a re-import. If anything fails, the transaction rolls back and
the previous map stays exactly as it was.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.gis_models import CriticalFacility, RoadSegment, Waterway
from app.domain.models import RoutingEdge, RoutingImport, RoutingNode
from app.routing.network import EdgeInput, NetworkInfo, RoadNetwork
from app.routing.osm_network import (
    ATTRIBUTION_TEXT,
    MODES,
    OsmExtract,
    OsmFeature,
    Stretch,
    build_stretches,
    iter_directions,
)

IMPORTER = "kathmandu_road_network"
SOURCE = "OpenStreetMap"
ATTRIBUTION = ATTRIBUTION_TEXT
BATCH_SIZE = 5_000

T = TypeVar("T")


@dataclass(frozen=True)
class Bounds:
    west: float
    south: float
    east: float
    north: float

    def contains(self, lon: float, lat: float) -> bool:
        return self.west <= lon <= self.east and self.south <= lat <= self.north

    def as_dict(self) -> dict[str, float]:
        return {"west": self.west, "south": self.south, "east": self.east, "north": self.north}


def overpass_query(bounds: Bounds) -> str:
    """Overpass QL for the same data the importer reads.

    Overpass takes the box as (south, west, north, east); getting this order
    wrong was the bug in the old OSMnx script, which passed (north, south, east,
    west) to a library that expects (left, bottom, right, top).
    """
    box = f"{bounds.south},{bounds.west},{bounds.north},{bounds.east}"
    return (
        "[out:xml][timeout:300];("
        f'way["highway"]({box});'
        f'way["waterway"~"^(river|stream|canal|drain)$"]({box});'
        f'nwr["amenity"~"^(hospital|clinic|police|fire_station|school|college|university)$"]({box});'
        ");(._;>;);out body;"
    )


def stretches_in_bounds(stretches: Iterable[Stretch], bounds: Bounds) -> list[Stretch]:
    """Keep stretches with at least one point inside the import box."""
    return [s for s in stretches if any(bounds.contains(lon, lat) for lon, lat in s.coords)]


def import_version_for(path: Path, osm_base: datetime | None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    stamp = (osm_base or datetime.now(tz=UTC)).strftime("%Y%m%dT%H%M%SZ")
    return f"osm-{stamp}-{digest.hexdigest()[:12]}"


def _batches(rows: Sequence[T], size: int = BATCH_SIZE) -> Iterator[Sequence[T]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def _wkt_line(coords: Sequence[tuple[float, float]]) -> str:
    return "SRID=4326;LINESTRING(" + ",".join(f"{x:.7f} {y:.7f}" for x, y in coords) + ")"


def _wkt_point(lon: float, lat: float) -> str:
    return f"SRID=4326;POINT({lon:.7f} {lat:.7f})"


def node_rows(
    stretches: Sequence[Stretch], coords: dict[int, tuple[float, float]], meta: dict[str, Any]
) -> list[dict[str, Any]]:
    junctions = sorted({node for s in stretches for node in (s.start, s.end)})
    return [
        {
            "external_id": str(node),
            "location": _wkt_point(*coords[node]),
            "source": SOURCE,
            "fetched_at": meta["fetched_at"],
            "import_version": meta["import_version"],
            "source_tags": {"osm_node_id": node},
        }
        for node in junctions
    ]


def edge_rows(stretches: Sequence[Stretch], meta: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for stretch in stretches:
        attrs = stretch.attributes
        for suffix, along, access in iter_directions(stretch):
            nodes = stretch.nodes if along else list(reversed(stretch.nodes))
            coords = stretch.coords if along else list(reversed(stretch.coords))
            reverse_access = attrs.backward if along else attrs.forward
            one_way = all(value == "no" for value in reverse_access)
            rows.append(
                {
                    "external_id": f"{stretch.id}:{suffix}",
                    "physical_segment_id": stretch.id,
                    "from_node_id": str(nodes[0]),
                    "to_node_id": str(nodes[-1]),
                    "name": attrs.name[:255] if attrs.name else None,
                    "highway_class": attrs.highway[:64],
                    "length_m": stretch.length_m,
                    "speed_kph": attrs.speeds[0],
                    "speed_motorcycle_kph": attrs.speeds[1],
                    "speed_foot_kph": attrs.speeds[2],
                    "speed_source": attrs.speed_source[:128],
                    "one_way": one_way,
                    "bridge": attrs.bridge,
                    "layer": attrs.layer,
                    "access_car": access[MODES.index("car")],
                    "access_motorcycle": access[MODES.index("motorcycle")],
                    "access_foot": access[MODES.index("foot")],
                    "osm_way_ids": stretch.osm_way_ids,
                    "geometry": _wkt_line(coords),
                    "source": SOURCE,
                    "fetched_at": meta["fetched_at"],
                    "import_version": meta["import_version"],
                    "source_tags": {**stretch.tags, "tunnel": attrs.tunnel},
                }
            )
    return rows


def _metadata(meta: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "source": SOURCE,
        "attribution": ATTRIBUTION,
        "source_importer": IMPORTER,
        "import_version": meta["import_version"],
        "fetched_at": meta["fetched_at"].isoformat(),
        **extra,
    }


def road_rows(stretches: Sequence[Stretch], meta: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "osm_id": stretch.id,
            "name": stretch.attributes.name[:255] if stretch.attributes.name else None,
            "road_class": stretch.attributes.highway[:64],
            "geometry": _wkt_line(stretch.coords),
            "osm_metadata": _metadata(
                meta,
                physical_segment_id=stretch.id,
                osm_way_ids=stretch.osm_way_ids,
                length_m=round(stretch.length_m, 1),
                **stretch.tags,
            ),
        }
        for stretch in stretches
    ]


def feature_rows(
    features: Iterable[OsmFeature], meta: dict[str, Any], bounds: Bounds
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    waterways: list[dict[str, Any]] = []
    facilities: list[dict[str, Any]] = []
    for feature in features:
        if not any(bounds.contains(lon, lat) for lon, lat in feature.coords):
            continue
        osm_id = f"{feature.osm_type}/{feature.osm_id}"
        metadata = _metadata(meta, **{k: v for k, v in feature.tags.items() if len(k) < 64})
        name = feature.tags.get("name")
        if feature.kind == "waterway" and len(feature.coords) >= 2:
            waterways.append(
                {
                    "osm_id": osm_id,
                    "name": name[:255] if name else None,
                    "waterway_type": feature.tags.get("waterway", "other")[:64],
                    "geometry": _wkt_line(feature.coords),
                    "osm_metadata": metadata,
                }
            )
        elif feature.kind == "facility":
            lon = sum(c[0] for c in feature.coords) / len(feature.coords)
            lat = sum(c[1] for c in feature.coords) / len(feature.coords)
            facilities.append(
                {
                    "osm_id": osm_id,
                    "name": name[:255] if name else None,
                    "facility_type": feature.tags.get("amenity", "other")[:64],
                    "geometry": _wkt_point(lon, lat),
                    "osm_metadata": metadata,
                }
            )
    return waterways, facilities


async def _upsert_keep_ids(
    session: AsyncSession, model: Any, rows: Sequence[dict[str, Any]], version: str
) -> None:
    """Upsert by ``osm_id`` (keeps row ids), then drop this importer's stale rows."""
    for batch in _batches(rows):
        statement = insert(model).values(list(batch))
        update: dict[str, Any] = {
            column: statement.excluded[column]
            for column in ("name", "geometry", "metadata")
            if column in statement.excluded
        }
        for column in ("road_class", "waterway_type", "facility_type"):
            if column in statement.excluded:
                update[column] = statement.excluded[column]
        update["updated_at"] = func.now()
        await session.execute(
            statement.on_conflict_do_update(index_elements=["osm_id"], set_=update)
        )
    metadata = model.__table__.c.metadata
    await session.execute(
        delete(model).where(
            metadata["source_importer"].astext == IMPORTER,
            metadata["import_version"].astext != version,
        )
    )


@dataclass
class ImportResult:
    import_version: str
    counts: dict[str, int]


async def write_network(
    session: AsyncSession,
    extract: OsmExtract,
    *,
    bounds: Bounds,
    import_version: str,
    source_file: str,
) -> ImportResult:
    """Replace the routing network atomically. The caller commits or rolls back."""
    fetched_at = datetime.now(tz=UTC)
    meta = {"fetched_at": fetched_at, "import_version": import_version}
    stretches = stretches_in_bounds(build_stretches(extract), bounds)
    nodes = node_rows(stretches, extract.coords, meta)
    edges = edge_rows(stretches, meta)
    roads = road_rows(stretches, meta)
    waterways, facilities = feature_rows(extract.features, meta, bounds)
    counts = {
        "junctions": len(nodes),
        "stretches": len(stretches),
        "directed_edges": len(edges),
        "waterways": len(waterways),
        "facilities": len(facilities),
    }

    # Serialise concurrent imports; readers keep seeing the old map until commit.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('civix-road-import'))"))
    await session.execute(delete(RoutingEdge))
    await session.execute(delete(RoutingNode))
    for batch in _batches(nodes):
        await session.execute(insert(RoutingNode), list(batch))
    for batch in _batches(edges):
        await session.execute(insert(RoutingEdge), list(batch))
    await _upsert_keep_ids(session, RoadSegment, roads, import_version)
    if waterways:
        await _upsert_keep_ids(session, Waterway, waterways, import_version)
    if facilities:
        await _upsert_keep_ids(session, CriticalFacility, facilities, import_version)
    existing = await session.scalar(
        select(RoutingImport.id).where(RoutingImport.import_version == import_version)
    )
    if existing is not None:
        await session.execute(delete(RoutingImport).where(RoutingImport.id == existing))
    session.add(
        RoutingImport(
            import_version=import_version,
            source=SOURCE,
            source_file=source_file[:512],
            osm_base=extract.osm_base,
            bounds=bounds.as_dict(),
            counts=counts,
        )
    )
    await session.flush()
    return ImportResult(import_version=import_version, counts=counts)


def network_from_extract(extract: OsmExtract, bounds: Bounds | None = None) -> RoadNetwork:
    """Build the in-memory router straight from an OSM extract, without a database.

    Used by tests and dry runs; it produces exactly what the database import
    followed by :func:`app.routing.loader.load_network` would.
    """
    stretches = build_stretches(extract)
    if bounds is not None:
        stretches = stretches_in_bounds(stretches, bounds)
    nodes = {str(n): extract.coords[n] for s in stretches for n in (s.start, s.end)}
    edges: list[EdgeInput] = []
    for stretch in stretches:
        attrs = stretch.attributes
        for suffix, along, access in iter_directions(stretch):
            ordered = stretch.nodes if along else list(reversed(stretch.nodes))
            reverse_access = attrs.backward if along else attrs.forward
            edges.append(
                EdgeInput(
                    id=f"{stretch.id}:{suffix}",
                    physical_segment_id=stretch.id,
                    from_node=str(ordered[0]),
                    to_node=str(ordered[-1]),
                    coords=list(stretch.coords if along else reversed(stretch.coords)),
                    length_m=stretch.length_m,
                    name=attrs.name,
                    highway_class=attrs.highway,
                    speed_source=attrs.speed_source,
                    access=access,
                    speeds_kph=attrs.speeds,
                    layer=attrs.layer,
                    bridge=attrs.bridge,
                    one_way=all(value == "no" for value in reverse_access),
                    provenance={"source": SOURCE},
                    osm_way_ids=tuple(stretch.osm_way_ids),
                )
            )
    return RoadNetwork(
        nodes,
        edges,
        NetworkInfo(source=SOURCE, osm_base=extract.osm_base, attribution=ATTRIBUTION_TEXT),
    )
