"""Builds the client's service-area hint from the same files the server loads.

    python frontend/scripts/build-service-area.py

Reads data/boundaries (the 18 municipalities in service_area.json), joins them, widens
the outline by about 100 m and simplifies it, and writes one small JSON file for the web
client and one for the mobile client. A hint only: the server still decides, and a point
near the edge is never warned about wrongly. Run it again whenever the boundaries change.
"""
import json
from pathlib import Path

from shapely.geometry import shape, mapping
from shapely.ops import unary_union

root = Path(__file__).resolve().parents[2]
data = root / "data" / "boundaries"
keep = {m["osm_id"] for m in json.loads((data / "service_area.json").read_text("utf-8"))["municipalities"]}
features = json.loads((data / "kathmandu_valley_municipalities.geojson").read_text("utf-8"))["features"]
parts = [shape(f["geometry"]) for f in features if f["properties"].get("osm_id") in keep]
assert len(parts) == len(keep), (len(parts), len(keep))
area = unary_union([p.buffer(0.0005) for p in parts]).simplify(0.0004)
polys = [area] if area.geom_type == "Polygon" else list(area.geoms)
rings = [[[round(x, 4), round(y, 4)] for x, y in mapping(p)["coordinates"][0]] for p in polys]
out = {"municipalities": len(parts), "bbox": [round(v, 4) for v in area.bounds], "rings": rings}
text = json.dumps(out, separators=(",", ":"))
for target in (root / "frontend/src/lib/service-area.json", root / "citizen-mobile/src/account/service-area.json"):
    target.write_text(text, "utf-8")
print(len(parts), "municipalities,", len(rings), "rings,", sum(len(r) for r in rings), "points,", len(text), "bytes")
