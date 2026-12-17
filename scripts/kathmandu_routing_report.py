"""Prove the imported Kathmandu road network works: size, connectivity, timed routes, a closure.

Run after ``scripts/build_kathmandu_routing_data.py`` has imported a map::

    python scripts/kathmandu_routing_report.py --out data/generated/routing-report
    python scripts/kathmandu_routing_report.py --out data/generated/routing-report --plot   # also draws PNGs

The place coordinates below are approximate points in each neighbourhood, chosen by hand.
Times are estimates from the configured road speeds, not measured traffic.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.domain.enums import (
    EvidenceStatus,
    RoadCondition,
    RoadEvidenceSource,
    RoutingMode,
    Vehicle,
)
from app.infrastructure.database import get_session_factory
from app.routing.loader import load_network
from app.routing.network import RoadNetwork, RoutingError
from app.routing.types import CalculatedRoute, EvidenceRecord, RoutePoint

PLACES: dict[str, tuple[float, float]] = {
    "Kalanki": (27.6931, 85.2811),
    "Thapathali": (27.6907, 85.3190),
    "Balkhu": (27.6845, 85.2960),
    "Koteshwor": (27.6787, 85.3498),
    "Kirtipur": (27.6780, 85.2780),
    "Baneshwor": (27.6889, 85.3361),
    "Bhaktapur": (27.6722, 85.4280),
    "Ratnapark": (27.7058, 85.3150),
    "Budhanilkantha": (27.7653, 85.3653),
    "Patan": (27.6727, 85.3253),
}
TRIPS = [
    ("Kalanki", "Thapathali"),
    ("Balkhu", "Koteshwor"),
    ("Kirtipur", "Baneshwor"),
    ("Bhaktapur", "Ratnapark"),
    ("Budhanilkantha", "Patan"),
]


def _point(name: str) -> RoutePoint:
    lat, lon = PLACES[name]
    return RoutePoint(lat, lon)


def _summary(route: CalculatedRoute) -> dict[str, Any]:
    return {
        "distance_km": round(route.distance_m / 1000, 2),
        "estimated_minutes": round(route.duration_seconds / 60, 1),
        "calculation_ms": round(route.calculation_ms, 1),
        "junctions_expanded": route.provenance.get("junctions_expanded"),
        "start_snap_m": round(route.origin_snap_distance_m or 0),
        "end_snap_m": round(route.destination_snap_distance_m or 0),
        "warnings": route.warnings,
    }


def _closure(segment: str) -> EvidenceRecord:
    now = datetime.now(tz=UTC)
    return EvidenceRecord(
        id=f"report-closure-{segment}",
        source_type=RoadEvidenceSource.MUNICIPALITY_REPORT,
        physical_segment_id=segment,
        condition=RoadCondition.IMPASSABLE,
        confidence=1.0,
        status=EvidenceStatus.VERIFIED,
        observed_at=now - timedelta(minutes=1),
        expires_at=now + timedelta(hours=1),
        provenance={"source": "kathmandu_routing_report (simulated closure for the proof)"},
    )


def _middle_stretch(route: CalculatedRoute) -> dict[str, Any]:
    """The named stretch of at least 100 m closest to the middle of the route."""
    half = route.distance_m / 2
    travelled = 0.0
    best: tuple[float, Any] | None = None
    for edge in route.edges[1:-1]:
        centre = travelled + edge.length_m / 2
        travelled += edge.length_m
        if edge.length_m < 100:
            continue
        score = abs(centre - half) - (500 if edge.name else 0)
        if best is None or score < best[0]:
            best = (score, edge)
    if best is None:
        raise SystemExit("No stretch of 100 m or more in the middle of the route.")
    edge = best[1]
    return {
        "stretch_id": edge.physical_segment_id,
        "name": edge.name or "(unnamed)",
        "highway": edge.highway_class,
        "length_m": round(edge.length_m),
        "osm_way_ids": list(edge.osm_way_ids),
        "coordinates": [[p.longitude, p.latitude] for p in edge.geometry],
    }


def _latin(closed: dict[str, Any]) -> str:
    """Common plot fonts have no Devanagari, so label the PNG with the Latin part or the OSM way."""
    latin = "".join(ch for ch in closed["name"] if ord(ch) < 0x0900).strip(" /-()")
    return latin or "OSM way " + ", ".join(str(w) for w in closed["osm_way_ids"])


def _line(route: CalculatedRoute) -> list[list[float]]:
    return [[p.longitude, p.latitude] for p in route.coordinates]


def _plot(
    network: RoadNetwork,
    before: CalculatedRoute,
    after: CalculatedRoute | None,
    closed: dict[str, Any] | None,
    title: str,
    path: Path,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    lines = [_line(before)] + ([_line(after)] if after else [])
    lons = [x for line in lines for x, _ in line]
    lats = [y for line in lines for _, y in line]
    pad = 0.008
    west, east = min(lons) - pad, max(lons) + pad
    south, north = min(lats) - pad, max(lats) + pad
    roads = [
        s.coords
        for s in network.stretches
        if any(west <= lon <= east and south <= lat <= north for lon, lat in s.coords)
    ]
    fig, ax = plt.subplots(figsize=(11, 8), dpi=130)
    ax.add_collection(LineCollection(roads, colors="#b8c2cc", linewidths=0.4))
    x, y = zip(*_line(before), strict=True)
    ax.plot(x, y, color="#1f77b4", linewidth=3, label=f"Route: {before.distance_m / 1000:.2f} km")
    if after:
        x, y = zip(*_line(after), strict=True)
        ax.plot(
            x,
            y,
            color="#2ca02c",
            linewidth=3,
            linestyle="--",
            label=f"Detour after closure: {after.distance_m / 1000:.2f} km",
        )
    if closed:
        x, y = zip(*closed["coordinates"], strict=True)
        ax.plot(x, y, color="#d62728", linewidth=6, label=f"Closed: {_latin(closed)}")
    start, end = before.coordinates[0], before.coordinates[-1]
    ax.scatter([start.longitude], [start.latitude], s=80, color="#2ca02c", zorder=5, label="Start")
    ax.scatter(
        [end.longitude],
        [end.latitude],
        s=80,
        color="#d62728",
        marker="s",
        zorder=5,
        label="Destination",
    )
    ax.set_xlim(west, east)
    ax.set_ylim(south, north)
    ax.set_aspect(1 / 0.886)  # cos(27.7°): keeps the map from looking stretched
    ax.set_title(title, fontsize=11)
    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.legend(loc="upper left", fontsize=8)
    fig.text(0.99, 0.01, "Roads: © OpenStreetMap contributors (ODbL)", ha="right", fontsize=7)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


async def _load() -> RoadNetwork:
    async with get_session_factory()() as session:
        network = await load_network(session)
    if network is None:
        raise SystemExit(
            "No road map has been imported. Run scripts/build_kathmandu_routing_data.py first."
        )
    return network


def run(out: Path, plot: bool) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    network = asyncio.run(_load())
    report: dict[str, Any] = {
        "network": network.stats(),
        "load_seconds": round(time.perf_counter() - started, 1),
        "import_version": network.info.import_version,
        "osm_base": network.info.osm_base,
        "largest_connected_share": {
            v.value: round(network.largest_component_share(v), 4) for v in Vehicle
        },
        "note": "Place points are approximate. Times are estimates from configured road speeds.",
        "routes": [],
    }
    for origin, destination in TRIPS:
        row: dict[str, Any] = {"from": origin, "to": destination}
        for vehicle in Vehicle:
            try:
                route = network.route(
                    _point(origin), _point(destination), vehicle=vehicle, mode=RoutingMode.FASTEST
                )
                row[vehicle.value] = _summary(route)
                if vehicle is Vehicle.CAR and plot:
                    name = f"route-{origin.lower()}-{destination.lower()}.png"
                    _plot(
                        network,
                        route,
                        None,
                        None,
                        f"{origin} → {destination} by car (FASTEST)",
                        out / name,
                    )
            except RoutingError as exc:
                row[vehicle.value] = {"error": exc.code, "message": str(exc)}
        report["routes"].append(row)

    before = network.route(
        _point("Kalanki"), _point("Thapathali"), vehicle=Vehicle.CAR, mode=RoutingMode.FASTEST
    )
    closed = _middle_stretch(before)
    evidence = [_closure(closed["stretch_id"])]
    after_route: CalculatedRoute | None
    try:
        after_route = network.route(
            _point("Kalanki"),
            _point("Thapathali"),
            vehicle=Vehicle.CAR,
            mode=RoutingMode.FASTEST,
            evidence=evidence,
        )
        after: dict[str, Any] = _summary(after_route)
        after["uses_closed_stretch"] = any(
            e.physical_segment_id == closed["stretch_id"] for e in after_route.edges
        )
        after["closed_stretches"] = after_route.provenance.get("closed_stretches")
        after["overlap_blocked_stretches"] = after_route.provenance.get("overlap_blocked_stretches")
    except RoutingError as exc:
        after_route = None
        after = {"error": exc.code, "message": str(exc)}
    report["closure"] = {
        "trip": "Kalanki → Thapathali by car",
        "closed": {k: v for k, v in closed.items() if k != "coordinates"},
        "before": _summary(before),
        "after": after,
    }
    if plot:
        _plot(
            network,
            before,
            after_route,
            closed,
            f"Kalanki → Thapathali by car: closing {_latin(closed)} ({closed['stretch_id']})",
            out / "closure-kalanki-thapathali.png",
        )
    (out / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, default=Path("data/generated/routing-report"))
    parser.add_argument(
        "--plot", action="store_true", help="Also draw PNG maps (needs matplotlib)."
    )
    args = parser.parse_args()
    report = run(args.out, args.plot)
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "routes"},
            indent=2,
            ensure_ascii=False,
            default=str,
        )
    )
    for row in report["routes"]:
        for vehicle in Vehicle:
            r = row[vehicle.value]
            if "error" in r:
                print(f"{row['from']:>15} → {row['to']:<11} {vehicle.value:<10} {r['error']}")
            else:
                print(
                    f"{row['from']:>15} → {row['to']:<11} {vehicle.value:<10} "
                    f"{r['distance_km']:>6} km {r['estimated_minutes']:>6} min "
                    f"{r['calculation_ms']:>6} ms"
                )


if __name__ == "__main__":
    main()
