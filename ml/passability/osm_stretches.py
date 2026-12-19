"""Cut the OpenStreetMap valley extract into road stretches and waterway lines.

Input : the .osm extract (ODbL, (c) OpenStreetMap contributors).
Output: D:/civix-passability/osm/stretches.csv and waterways.csv

A stretch is a run of consecutive nodes of one highway way, at most MAX_LEN metres
long (it is cut at a node, so a single long segment can exceed it). The id is
"<way id>-<k>". It is a stand-in until the routing branch publishes its own ids.
"""
import csv
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from pyproj import Transformer

OSM = Path("C:/codes/civix ai final/kathmandu-valley.osm")
OUT = Path("D:/civix-passability/osm")
MAX_LEN = 250.0
# Roads people drive on. Footways, paths, steps and cycleways are not passability targets here.
DRIVABLE = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
    "service", "track", "living_street", "road",
    "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
}
WATERWAY = {"river", "stream", "canal", "drain", "ditch"}
TO_UTM = Transformer.from_crs(4326, 32645, always_xy=True)


def read(osm=OSM):
    nodes, roads, waters = {}, [], []
    for _, el in ET.iterparse(osm):
        if el.tag == "node":
            nodes[int(el.get("id"))] = (float(el.get("lat")), float(el.get("lon")))
        elif el.tag == "way":
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            refs = [int(n.get("ref")) for n in el.findall("nd")]
            if tags.get("highway") in DRIVABLE:
                roads.append((int(el.get("id")), tags, refs))
            elif tags.get("waterway") in WATERWAY:
                waters.append((int(el.get("id")), tags, refs))
        if el.tag in ("node", "way", "relation"):
            el.clear()
    return nodes, roads, waters


def split(way_id, tags, refs, nodes):
    pts = [nodes[r] for r in refs if r in nodes]
    if len(pts) < 2:
        return
    xs, ys = TO_UTM.transform([p[1] for p in pts], [p[0] for p in pts])
    piece, length, k = [0], 0.0, 0
    for i in range(1, len(pts)):
        seg = ((xs[i] - xs[i - 1]) ** 2 + (ys[i] - ys[i - 1]) ** 2) ** 0.5
        piece.append(i)
        length += seg
        if length >= MAX_LEN or i == len(pts) - 1:
            idx = piece
            mid = pts[idx[len(idx) // 2]]
            yield {
                "stretch_id": f"{way_id}-{k}", "way_id": way_id, "seq": k,
                "highway": tags["highway"], "name": tags.get("name", ""), "name_ne": tags.get("name:ne", ""),
                "ref": tags.get("ref", ""), "bridge": tags.get("bridge", ""), "tunnel": tags.get("tunnel", ""),
                "surface": tags.get("surface", ""), "lanes": tags.get("lanes", ""),
                "length_m": round(length, 1), "lat": round(mid[0], 6), "lon": round(mid[1], 6),
                "coords": ";".join(f"{pts[j][1]:.6f} {pts[j][0]:.6f}" for j in idx),
            }
            piece, length, k = [i], 0.0, k + 1


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    nodes, roads, waters = read()
    cols = ["stretch_id", "way_id", "seq", "highway", "name", "name_ne", "ref", "bridge", "tunnel",
            "surface", "lanes", "length_m", "lat", "lon", "coords"]
    n = 0
    with open(OUT / "stretches.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols, lineterminator="\n")
        w.writeheader()
        for way_id, tags, refs in roads:
            for row in split(way_id, tags, refs, nodes):
                w.writerow(row)
                n += 1
    with open(OUT / "waterways.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["way_id", "waterway", "name", "coords"])
        for way_id, tags, refs in waters:
            pts = [nodes[r] for r in refs if r in nodes]
            if len(pts) >= 2:
                w.writerow([way_id, tags["waterway"], tags.get("name", ""), ";".join(f"{p[1]:.6f} {p[0]:.6f}" for p in pts)])
    print(n, "stretches,", len(roads), "road ways,", len(waters), "waterway ways")


if __name__ == "__main__":
    sys.exit(main())
