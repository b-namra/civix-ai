"""Load the imported road network from PostGIS into memory."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Vehicle
from app.domain.models import RoutingEdge, RoutingImport, RoutingNode
from app.routing.network import EdgeInput, NetworkInfo, RoadNetwork
from app.routing.osm_network import ATTRIBUTION_TEXT


async def latest_import(session: AsyncSession) -> RoutingImport | None:
    record: RoutingImport | None = await session.scalar(
        select(RoutingImport).order_by(RoutingImport.imported_at.desc()).limit(1)
    )
    return record


async def load_network(session: AsyncSession) -> RoadNetwork | None:
    """Return the active network, or ``None`` when no map has been imported."""
    record = await latest_import(session)
    if record is None:
        return None
    node_rows = await session.execute(
        select(
            RoutingNode.external_id,
            func.ST_X(RoutingNode.location),
            func.ST_Y(RoutingNode.location),
        )
    )
    nodes = {external_id: (lon, lat) for external_id, lon, lat in node_rows}
    if not nodes:
        return None
    edge_rows = await session.execute(
        select(
            RoutingEdge.external_id,
            RoutingEdge.physical_segment_id,
            RoutingEdge.from_node_id,
            RoutingEdge.to_node_id,
            func.ST_AsGeoJSON(RoutingEdge.geometry, 7),
            RoutingEdge.length_m,
            RoutingEdge.name,
            RoutingEdge.highway_class,
            RoutingEdge.speed_source,
            RoutingEdge.access_car,
            RoutingEdge.access_motorcycle,
            RoutingEdge.access_foot,
            RoutingEdge.speed_kph,
            RoutingEdge.speed_motorcycle_kph,
            RoutingEdge.speed_foot_kph,
            RoutingEdge.layer,
            RoutingEdge.bridge,
            RoutingEdge.one_way,
            RoutingEdge.osm_way_ids,
        ).order_by(RoutingEdge.external_id)
    )
    edges = [
        EdgeInput(
            id=row[0],
            physical_segment_id=row[1],
            from_node=row[2],
            to_node=row[3],
            coords=[(float(x), float(y)) for x, y in json.loads(row[4])["coordinates"]],
            length_m=row[5],
            name=row[6],
            highway_class=row[7],
            speed_source=row[8],
            access=(row[9], row[10], row[11]),
            speeds_kph=(row[12], row[13] or row[12], row[14] or 4.5),
            layer=row[15],
            bridge=row[16],
            one_way=row[17],
            provenance={"source": "OpenStreetMap"},
            osm_way_ids=tuple(row[18] or ()),
        )
        for row in edge_rows
    ]
    info = NetworkInfo(
        source="OpenStreetMap",
        import_version=record.import_version,
        osm_base=record.osm_base,
        imported_at=record.imported_at,
        attribution=ATTRIBUTION_TEXT,
    )

    def build() -> RoadNetwork:
        network = RoadNetwork(nodes, edges, info)
        for vehicle in Vehicle:
            network.main_component(vehicle)  # computed once, so the first route is fast
        return network

    # Building the graph is CPU work; keep the event loop free while it runs.
    return await asyncio.to_thread(build)


async def latest_import_version(session: AsyncSession) -> tuple[str, datetime] | None:
    record = await latest_import(session)
    return None if record is None else (record.import_version, record.imported_at)
