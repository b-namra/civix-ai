"""OSM data import script for the Civix pilot area (Phase 1).

Downloads an OpenStreetMap extract for the Kathmandu Valley bounding box and
imports road segments, administrative boundaries, critical facilities and POIs
into the local PostGIS database. The script is idempotent: re-running it does
not create duplicate rows because ``osm_id`` is unique on every target table.
"""

from __future__ import annotations

import argparse
import logging
import sys
import xml.etree.ElementTree as ET
from typing import Any

import httpx
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.domain.gis_models import (
    AdministrativeBoundary,
    CriticalFacility,
    PointOfInterest,
    RoadSegment,
)
from app.infrastructure.config import settings

logger = logging.getLogger(__name__)

OVERPASS_BBOX = "85.25,27.65,85.40,27.75"
OVERPASS_URL = "https://overpass-api.de/api/map"

CRITICAL_FACILITY_TAGS = {
    ("amenity", "hospital"): "hospital",
    ("amenity", "clinic"): "clinic",
    ("amenity", "police"): "police",
    ("amenity", "fire_station"): "fire_station",
    ("amenity", "school"): "school",
}
POI_TAGS = {
    ("amenity", "marketplace"): "marketplace",
    ("amenity", "bus_station"): "transport",
    ("tourism", "attraction"): "tourism",
    ("shop", "supermarket"): "retail",
}


def _download_overpass_bbox(bbox: str) -> bytes:
    url = f"{OVERPASS_URL}?bbox={bbox}"
    logger.info("Downloading OSM data from %s", url)
    with httpx.Client() as client:
        resp = client.get(url, timeout=120.0)
        resp.raise_for_status()
        return resp.content


def _parse_osm_xml(data: bytes) -> dict[str, Any]:
    root = ET.fromstring(data)
    nodes: dict[str, dict[str, Any]] = {}
    for node in root.findall("node"):
        nid = node.get("id")
        lat = float(node.get("lat", 0))
        lon = float(node.get("lon", 0))
        tags = {tag.get("k"): tag.get("v") for tag in node.findall("tag")}
        nodes[nid] = {"lat": lat, "lon": lon, "tags": tags}

    ways: dict[str, dict[str, Any]] = {}
    for way in root.findall("way"):
        wid = way.get("id")
        nds = [nd.get("ref") for nd in way.findall("nd")]
        tags = {tag.get("k"): tag.get("v") for tag in way.findall("tag")}
        ways[wid] = {"nodes": nds, "tags": tags}

    relations: list[dict[str, Any]] = []
    for rel in root.findall("relation"):
        tags = {tag.get("k"): tag.get("v") for tag in rel.findall("tag")}
        members = [
            {
                "ref": m.get("ref"),
                "type": m.get("type"),
                "role": m.get("role", ""),
            }
            for m in rel.findall("member")
        ]
        relations.append({"tags": tags, "members": members})

    return {"nodes": nodes, "ways": ways, "relations": relations}


def _extract_road_segments(
    parsed: dict[str, Any],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    nodes = parsed["nodes"]
    for wid, way in parsed["ways"].items():
        highway = way["tags"].get("highway")
        if not highway:
            continue
        road_class = (
            "motorway"
            if highway == "motorway"
            else "trunk"
            if highway == "trunk"
            else "primary"
            if highway == "primary"
            else "secondary"
            if highway == "secondary"
            else "tertiary"
            if highway == "tertiary"
            else "residential"
            if highway in ("residential", "living_street", "unclassified")
            else "service"
            if highway == "service"
            else "footway"
            if highway in ("footway", "path")
            else "other"
        )
        coords = []
        for nid in way["nodes"]:
            if nid in nodes:
                coords.append((nodes[nid]["lon"], nodes[nid]["lat"]))
        if len(coords) < 2:
            continue
        name = way["tags"].get("name")
        records.append(
            {
                "osm_id": f"way/{wid}",
                "name": name,
                "road_class": road_class,
                "geometry": from_shape(LineString(coords), srid=4326),
                "osm_metadata": {
                    k: v
                    for k, v in way["tags"].items()
                    if k in ("highway", "oneway", "surface", "lanes")
                },
            }
        )
    return records


def _extract_admin_boundaries(
    parsed: dict[str, Any],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    nodes = parsed["nodes"]
    ways = parsed["ways"]

    for rel in parsed["relations"]:
        if rel["tags"].get("boundary") != "administrative":
            continue
        admin_level = rel["tags"].get("admin_level")
        name = rel["tags"].get("name")
        rel_id = rel["tags"].get("ref:INSEE") or rel["tags"].get("name", "unknown")

        outer_rings: list[list[tuple[float, float]]] = []
        inner_rings: list[list[tuple[float, float]]] = []

        for member in rel["members"]:
            if member["type"] != "way":
                continue
            wid = member["ref"]
            way = ways.get(wid)
            if not way:
                continue
            coords = []
            for nid in way["nodes"]:
                if nid in nodes:
                    coords.append((nodes[nid]["lon"], nodes[nid]["lat"]))
            if len(coords) < 3:
                continue
            if member.get("role") == "inner":
                inner_rings.append(coords)
            else:
                outer_rings.append(coords)

        if not outer_rings:
            continue

        geom = None
        try:
            if len(outer_rings) == 1 and not inner_rings:
                geom = Polygon(outer_rings[0])
            else:
                polygons = []
                for ring in outer_rings:
                    poly = Polygon(ring)
                    if not poly.is_valid:
                        poly = poly.buffer(0)
                    polygons.append(poly)
                if inner_rings:
                    for ring in inner_rings:
                        poly = Polygon(ring)
                        if not poly.is_valid:
                            poly = poly.buffer(0)
                        polygons.append(poly)
                geom = (
                    MultiPolygon([polygons[0]])
                    if len(polygons) == 1
                    else MultiPolygon(polygons[:1])
                )
        except Exception as exc:
            logger.warning("Failed to build polygon for relation %s: %s", rel_id, exc)
            continue

        boundary_type = "ward"
        if admin_level == "4":
            boundary_type = "district"
        elif admin_level == "6":
            boundary_type = "municipality"
        elif admin_level in ("7", "8", "9", "10"):
            boundary_type = "ward"

        records.append(
            {
                "osm_id": f"relation/{rel_id}",
                "name": name,
                "boundary_type": boundary_type,
                "admin_level": int(admin_level) if admin_level and admin_level.isdigit() else None,
                "geometry": from_shape(geom, srid=4326),
                "osm_metadata": rel["tags"],
            }
        )
    return records


def _extract_critical_facilities(
    parsed: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    facilities: list[dict[str, Any]] = []
    pois: list[dict[str, Any]] = []

    for nid, node in parsed["nodes"].items():
        tags = node["tags"]
        matched_type = None
        for (key, val), ftype in CRITICAL_FACILITY_TAGS.items():
            if tags.get(key) == val:
                matched_type = ftype
                break
        if matched_type:
            facilities.append(
                {
                    "osm_id": f"node/{nid}",
                    "name": tags.get("name"),
                    "facility_type": matched_type,
                    "geometry": from_shape(Point(node["lon"], node["lat"]), srid=4326),
                    "osm_metadata": tags,
                }
            )
            continue

        matched_poi_type = None
        for (key, val), ptype in POI_TAGS.items():
            if tags.get(key) == val:
                matched_poi_type = ptype
                break
        if matched_poi_type:
            pois.append(
                {
                    "osm_id": f"node/{nid}",
                    "name": tags.get("name"),
                    "poi_type": matched_poi_type,
                    "geometry": from_shape(Point(node["lon"], node["lat"]), srid=4326),
                    "osm_metadata": tags,
                }
            )

    return facilities, pois


async def _bulk_upsert(session: AsyncSession, model: Any, records: list[dict[str, Any]]) -> int:
    if not records:
        return 0
    stmt = insert(model).values(records).on_conflict_do_nothing(index_elements=["osm_id"])
    result = await session.execute(stmt)
    return int(result.rowcount)


async def run_import(bbox: str = OVERPASS_BBOX) -> None:
    url = settings.effective_database_url
    if not url:
        logger.error("DATABASE_URL is not configured")
        sys.exit(1)

    engine = create_async_engine(url, pool_pre_ping=True, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis")))

    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)

    data = _download_overpass_bbox(bbox)
    parsed = _parse_osm_xml(data)

    roads = _extract_road_segments(parsed)
    facilities, pois = _extract_critical_facilities(parsed)
    boundaries = _extract_admin_boundaries(parsed)

    async with factory() as session:
        logger.info("Importing %d road segments...", len(roads))
        await _bulk_upsert(session, RoadSegment, roads)

        logger.info("Importing %d critical facilities...", len(facilities))
        await _bulk_upsert(session, CriticalFacility, facilities)

        logger.info("Importing %d points of interest...", len(pois))
        await _bulk_upsert(session, PointOfInterest, pois)

        logger.info("Importing %d administrative boundaries...", len(boundaries))
        await _bulk_upsert(session, AdministrativeBoundary, boundaries)

        await session.commit()

    await engine.dispose()
    logger.info("Import complete")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Import OSM data for the Civix pilot area")
    parser.add_argument(
        "--bbox",
        default=OVERPASS_BBOX,
        help="Overpass API bbox min_lon,min_lat,max_lon,max_lat",
    )
    args = parser.parse_args()
    import asyncio

    asyncio.run(run_import(args.bbox))


if __name__ == "__main__":
    main()
