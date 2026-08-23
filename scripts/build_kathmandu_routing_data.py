#!/usr/bin/env python3
"""Fetch attributed Kathmandu OSM data and import it into Civix PostGIS.

Install optional dependencies with ``pip install ".[routing-data]"``. The
command writes topology into PostGIS, not a giant browser graph. Stable OSM IDs
make repeated imports idempotent.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from geoalchemy2.shape import from_shape
from sqlalchemy.dialects.postgresql import insert

from app.domain.gis_models import CriticalFacility, RoadSegment, Waterway
from app.domain.models import RoutingEdge, RoutingNode
from app.infrastructure.config import settings
from app.infrastructure.database import get_session_factory

FACILITY_AMENITIES = {
    "hospital",
    "clinic",
    "police",
    "fire_station",
    "school",
    "college",
    "university",
}
WATERWAY_TYPES = {"river", "stream", "canal", "drain"}


def parse_args() -> argparse.Namespace:
    bounds = settings.routing_bounds
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--west", type=float, default=bounds["west"])
    parser.add_argument("--south", type=float, default=bounds["south"])
    parser.add_argument("--east", type=float, default=bounds["east"])
    parser.add_argument("--north", type=float, default=bounds["north"])
    parser.add_argument("--network-type", default="drive")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/generated/kathmandu-routing-manifest.json"),
    )
    return parser.parse_args()


def _tags(row: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key == "geometry" or value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            result[str(key)] = value
        elif isinstance(value, (list, tuple)):
            result[str(key)] = [str(item) for item in value]
    return result


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _osm_bool(value: Any) -> bool:
    """Parse OSM yes/no values without treating the string ``no`` as truthy."""
    return str(_first(value) or "").lower() in {"yes", "true", "1"}


def _speed(row: Any, highway: str) -> tuple[float, str]:
    raw = _first(row.get("maxspeed"))
    if raw:
        match = re.search(r"\d+(?:\.\d+)?", str(raw))
        if match:
            value = float(match.group())
            if "mph" in str(raw).lower():
                value *= 1.60934
            return value, f"OSM maxspeed={raw}"
    default = settings.routing_default_speeds_kph.get(
        highway, settings.routing_default_speeds_kph["unclassified"]
    )
    return default, f"Configured default for highway={highway}"


def fetch_osm(args: argparse.Namespace) -> tuple[Any, Any, Any, str]:
    try:
        import osmnx as ox
    except ImportError as exc:  # pragma: no cover - operator environment
        raise SystemExit('OSM pipeline requires: pip install ".[routing-data]"') from exc
    bbox = (args.north, args.south, args.east, args.west)
    graph = ox.graph.graph_from_bbox(
        bbox=bbox,
        network_type=args.network_type,
        simplify=True,
        retain_all=True,
    )
    waterways = ox.features.features_from_bbox(bbox=bbox, tags={"waterway": list(WATERWAY_TYPES)})
    facilities = ox.features.features_from_bbox(
        bbox=bbox, tags={"amenity": list(FACILITY_AMENITIES)}
    )
    version = datetime.now(tz=UTC).strftime("osm-%Y%m%dT%H%M%SZ")
    return graph, waterways, facilities, version


async def _upsert(session: Any, model: Any, values: dict[str, Any], key: Any) -> None:
    statement = (
        insert(model).values(**values).on_conflict_do_update(index_elements=[key], set_=values)
    )
    await session.execute(statement)


async def import_postgis(
    graph: Any, waterways: Any, facilities: Any, version: str
) -> dict[str, int]:
    import osmnx as ox

    fetched_at = datetime.now(tz=UTC)
    nodes_gdf, edges_gdf = ox.graph_to_gdfs(graph)
    counts = {
        "routing_nodes": 0,
        "routing_edges": 0,
        "roads": 0,
        "waterways": 0,
        "facilities": 0,
    }
    async with get_session_factory()() as session:
        for external_id, row in nodes_gdf.iterrows():
            values = {
                "external_id": str(external_id),
                "location": from_shape(row.geometry, srid=4326),
                "source": "OpenStreetMap",
                "fetched_at": fetched_at,
                "import_version": version,
                "source_tags": _tags(row),
            }
            await _upsert(session, RoutingNode, values, RoutingNode.external_id)
            counts["routing_nodes"] += 1

        for (u, v, key), row in edges_gdf.iterrows():
            osm_id = str(_first(row.get("osmid")) or f"{u}-{v}")
            external_id = f"{u}-{v}-{key}"
            physical = f"osm-way/{osm_id}"
            highway = str(_first(row.get("highway")) or "unclassified")
            speed, speed_source = _speed(row, highway)
            geometry = row.geometry
            edge_values = {
                "external_id": external_id,
                "physical_segment_id": physical,
                "from_node_id": str(u),
                "to_node_id": str(v),
                "name": str(_first(row.get("name"))) if row.get("name") is not None else None,
                "highway_class": highway,
                "length_m": float(row.get("length") or 0.0),
                "speed_kph": speed,
                "speed_source": speed_source,
                "one_way": _osm_bool(row.get("oneway")),
                "bridge": _osm_bool(row.get("bridge")),
                "geometry": from_shape(geometry, srid=4326),
                "source": "OpenStreetMap",
                "fetched_at": fetched_at,
                "import_version": version,
                "source_tags": _tags(row),
            }
            await _upsert(session, RoutingEdge, edge_values, RoutingEdge.external_id)
            counts["routing_edges"] += 1
            road_values = {
                "osm_id": external_id[:64],
                "name": edge_values["name"],
                "road_class": highway,
                "geometry": edge_values["geometry"],
                "osm_metadata": {
                    **_tags(row),
                    "source": "OpenStreetMap",
                    "fetched_at": fetched_at.isoformat(),
                    "import_version": version,
                    "physical_segment_id": physical,
                },
            }
            await _upsert(session, RoadSegment, road_values, RoadSegment.osm_id)
            counts["roads"] += 1

        for index, row in waterways.iterrows():
            values = {
                "osm_id": f"{index[0]}/{index[1]}"[:64],
                "name": row.get("name"),
                "waterway_type": str(_first(row.get("waterway")) or "other"),
                "geometry": from_shape(row.geometry, srid=4326),
                "osm_metadata": {
                    **_tags(row),
                    "source": "OpenStreetMap",
                    "fetched_at": fetched_at.isoformat(),
                    "import_version": version,
                },
            }
            await _upsert(session, Waterway, values, Waterway.osm_id)
            counts["waterways"] += 1

        for index, row in facilities.iterrows():
            geometry = row.geometry.centroid if row.geometry.geom_type != "Point" else row.geometry
            values = {
                "osm_id": f"{index[0]}/{index[1]}"[:64],
                "name": row.get("name"),
                "facility_type": str(_first(row.get("amenity")) or "other"),
                "geometry": from_shape(geometry, srid=4326),
                "osm_metadata": {
                    **_tags(row),
                    "source": "OpenStreetMap",
                    "fetched_at": fetched_at.isoformat(),
                    "import_version": version,
                },
            }
            await _upsert(session, CriticalFacility, values, CriticalFacility.osm_id)
            counts["facilities"] += 1
        await session.commit()
    return counts


async def main() -> None:
    args = parse_args()
    graph, waterways, facilities, version = fetch_osm(args)
    counts = {
        "routing_nodes": graph.number_of_nodes(),
        "routing_edges": graph.number_of_edges(),
        "waterways": len(waterways),
        "facilities": len(facilities),
    }
    if not args.dry_run:
        counts = await import_postgis(graph, waterways, facilities, version)
    manifest = {
        "source": "OpenStreetMap",
        "attribution": "© OpenStreetMap contributors",
        "import_version": version,
        "bounds": {key: getattr(args, key) for key in ("west", "south", "east", "north")},
        "counts": counts,
        "dry_run": args.dry_run,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
