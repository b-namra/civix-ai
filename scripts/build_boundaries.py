"""Turn an Overpass ``out geom`` response (admin_level 7 and 9 relations) into GeoJSON.

    python scripts/build_boundaries.py overpass.json data/boundaries

Writes ``kathmandu_valley_municipalities.geojson`` and ``kathmandu_valley_wards.geojson``
and prints a report (counts, wards per municipality, broken geometry). The query and the
licence are in ``data/boundaries/README.md``. Needs shapely; reads no network.

Polygons are assembled from the relations' outer and inner ways. Each ward's parent is the
municipality relation that lists it as a ``subarea`` member. Properties kept: name,
name:ne, admin_level, ward (number), parent_municipality, osm_id.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.polygon import orient
from shapely.ops import linemerge, polygonize, unary_union
from shapely.validation import explain_validity


def assemble(relation: dict) -> tuple[Polygon | MultiPolygon | None, list[str]]:
    problems: list[str] = []
    outer, inner = [], []
    for member in relation["members"]:
        if member["type"] != "way" or "geometry" not in member:
            continue
        line = [(p["lon"], p["lat"]) for p in member["geometry"] if p]
        if len(line) < 2:
            continue
        if member["role"] == "outer" or member["role"] == "":
            outer.append(line)
        elif member["role"] == "inner":
            inner.append(line)
    if not outer:
        return None, ["no outer ways"]
    merged = linemerge(outer)
    shells = list(polygonize(merged))
    if not shells:
        return None, ["outer ways do not close into a ring"]
    area = unary_union(shells)
    if inner:
        holes = list(polygonize(linemerge(inner)))
        if holes:
            area = area.difference(unary_union(holes))
    if not area.is_valid:
        problems.append(f"invalid geometry: {explain_validity(area)}")
        area = area.buffer(0)
    leftover = linemerge(outer).length - sum(p.exterior.length for p in shells if p.exterior)
    if abs(leftover) > 1e-9 and merged.geom_type == "MultiLineString":
        # outer ways that never closed were dropped by polygonize
        unused = len(list(merged.geoms)) - len(shells)
        if unused > 0:
            problems.append("some outer ways do not close; shape may be incomplete")
    if area.is_empty:
        return None, problems + ["empty geometry"]
    if isinstance(area, Polygon):
        area = MultiPolygon([area])
    elif not isinstance(area, MultiPolygon):
        area = MultiPolygon([g for g in getattr(area, "geoms", []) if isinstance(g, Polygon)])
    polys = [orient(p, 1.0) for p in area.geoms]
    return (polys[0] if len(polys) == 1 else MultiPolygon(polys)), problems


def rounded(geometry) -> dict:
    def r(x):
        return [round(v, 6) for v in x] if isinstance(x[0], (int, float)) else [r(i) for i in x]

    data = mapping(geometry)
    return {"type": data["type"], "coordinates": r(data["coordinates"])}


def main(src: Path, out_dir: Path) -> int:
    elements = json.loads(src.read_text(encoding="utf-8"))["elements"]
    stamp = json.loads(src.read_text(encoding="utf-8"))["osm3s"].get("timestamp_osm_base")
    munis = {e["id"]: e for e in elements if e["tags"]["admin_level"] == "7"}
    wards = {e["id"]: e for e in elements if e["tags"]["admin_level"] == "9"}

    def label(e):
        return e["tags"].get("name:en") or e["tags"].get("name") or str(e["id"])

    parent: dict[int, int] = {}
    listed: dict[int, int] = defaultdict(int)
    for mid, m in munis.items():
        for member in m["members"]:
            if member["role"] == "subarea" and member["type"] == "relation":
                listed[mid] += 1
                if member["ref"] in wards:
                    parent[member["ref"]] = mid
    report: list[str] = [f"OSM data timestamp: {stamp}"]
    features = {"municipalities": [], "wards": []}
    broken: dict[str, list[str]] = defaultdict(list)

    for kind, group in (("municipalities", munis), ("wards", wards)):
        for eid, e in sorted(group.items(), key=lambda kv: label(kv[1])):
            geom, problems = assemble(e)
            tags = e["tags"]
            props = {
                "name": tags.get("name"),
                "name:ne": tags.get("name:ne"),
                "admin_level": int(tags["admin_level"]),
                "osm_id": eid,
            }
            if kind == "wards":
                props["ward"] = int(tags["ward"]) if tags.get("ward", "").isdigit() else None
                props["parent_municipality"] = label(munis[parent[eid]]) if eid in parent else None
                if eid not in parent:
                    problems.append("no parent municipality lists it as a subarea")
                if props["ward"] is None:
                    problems.append("missing ward number")
            for p in problems:
                broken[label(e)].append(f"{tags.get('name')} ({eid}): {p}")
            if geom is not None:
                features[kind].append(
                    {"type": "Feature", "properties": props, "geometry": rounded(geom)}
                )

    out_dir.mkdir(parents=True, exist_ok=True)
    for kind, name in (("municipalities", "municipalities"), ("wards", "wards")):
        path = out_dir / f"kathmandu_valley_{name}.geojson"
        path.write_text(
            json.dumps({"type": "FeatureCollection", "features": features[kind]},
                       ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        report.append(f"{path}: {len(features[kind])} features, {path.stat().st_size} bytes")

    per: dict[str, list[int]] = defaultdict(list)
    for f in features["wards"]:
        per[f["properties"]["parent_municipality"] or "(none)"].append(f["properties"]["ward"])
    report.append("\nmunicipality: wards found / wards its relation lists / ward numbers missing")
    for mid, m in sorted(munis.items(), key=lambda kv: label(kv[1])):
        found = sorted(w for w in per.get(label(m), []) if w is not None)
        gaps = sorted(set(range(1, max(found + [listed[mid]]) + 1)) - set(found)) if found else []
        report.append(f"{label(m)}: {len(found)} / {listed[mid]} / {gaps}")
    if "(none)" in per:
        report.append(f"wards with no parent: {len(per['(none)'])}")
    report.append("\nproblems:")
    report.extend(f"  {line}" for lines in broken.values() for line in lines)
    print("\n".join(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]), Path(sys.argv[2])))
