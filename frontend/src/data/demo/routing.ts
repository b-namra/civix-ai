import type { Coordinate, NowcastFrame, RiskGrid, RouteComparison, RouteResult, RoutingContext } from "@/types/routing";

const points = {
  Kalanki: [85.2811, 27.6931], Balkhu: [85.296, 27.6845], Teku: [85.3006, 27.6924], Thapathali: [85.319, 27.6907], Koteshwor: [85.3498, 27.6787], Kuleshwor: [85.2898, 27.6905], Kalimati: [85.297, 27.699], Tripureshwor: [85.313, 27.695],
} as const;
type Place = keyof typeof points;
type Road = { id: string; a: Place; b: Place; name: string; risk: number; speed: number; stretch: number; bridge?: boolean };
const roads: Road[] = [
  { id: "kalanki-balkhu", a: "Kalanki", b: "Balkhu", name: "Ring Road", risk: .18, speed: 38, stretch: 1.12 },
  { id: "balkhu-bridge", a: "Balkhu", b: "Teku", name: "Balkhu Bridge approach", risk: .92, speed: 32, stretch: 1.12, bridge: true },
  { id: "teku-thapathali", a: "Teku", b: "Thapathali", name: "Tripura Marg", risk: .62, speed: 36, stretch: 1.12 },
  { id: "kalanki-kuleshwor", a: "Kalanki", b: "Kuleshwor", name: "Kuleshwor Road", risk: .1, speed: 31, stretch: 1.4 },
  { id: "kuleshwor-kalimati", a: "Kuleshwor", b: "Kalimati", name: "Kuleshwor Marg", risk: .08, speed: 30, stretch: 1.4 },
  { id: "kalimati-tripureshwor", a: "Kalimati", b: "Tripureshwor", name: "Kalimati Road", risk: .12, speed: 34, stretch: 1.4 },
  { id: "tripureshwor-thapathali", a: "Tripureshwor", b: "Thapathali", name: "Thapathali Road", risk: .1, speed: 34, stretch: 1.4 },
  { id: "thapathali-koteshwor", a: "Thapathali", b: "Koteshwor", name: "Araniko Highway", risk: .16, speed: 45, stretch: 1.12 },
];
const roadDistance = (road: Road) => { const [a, b] = [points[road.a], points[road.b]]; const latitude = ((a[1] + b[1]) / 2) * Math.PI / 180; return Math.hypot((a[0] - b[0]) * 111_320 * Math.cos(latitude), (a[1] - b[1]) * 111_320) * road.stretch; };
const feature = (road: Road): GeoJSON.Feature<GeoJSON.LineString> => ({ type: "Feature", id: road.id, properties: { id: road.id, physical_segment_id: road.id, name: road.name, risk: road.risk, condition: "PASSABLE", source: "SIMULATED_DEMO" }, geometry: { type: "LineString", coordinates: [points[road.a], points[road.b]].map((point) => [...point]) } });

export const demoRoutingContext: RoutingContext = {
  presets: Object.entries(points).filter(([name]) => ["Kalanki", "Balkhu", "Teku", "Thapathali", "Koteshwor"].includes(name)).map(([name, point]) => ({ name, lon: point[0], lat: point[1] })),
  roads: { type: "FeatureCollection", features: roads.map(feature) }, attribution: "© OpenStreetMap contributors", topology_source: "SIMULATED_DEMO", disclaimer: "Demo topology follows real place coordinates but is not an authoritative OSM extract.",
};

function closest(point: Coordinate): Place { return (Object.keys(points) as Place[]).reduce((best, place) => Math.hypot(points[place][1] - point.lat, points[place][0] - point.lon) < Math.hypot(points[best][1] - point.lat, points[best][0] - point.lon) ? place : best); }

function findRoads(start: Place, finish: Place, safe: boolean, closed: boolean) {
  const costs = new Map<Place, number>([[start, 0]]); const previous = new Map<Place, { place: Place; road: Road }>(); const open = new Set<Place>([start]);
  while (open.size) {
    const current = [...open].reduce((best, place) => (costs.get(place) ?? Infinity) < (costs.get(best) ?? Infinity) ? place : best); open.delete(current); if (current === finish) break;
    for (const road of roads) {
      if (closed && road.id === "balkhu-bridge") continue;
      const next = road.a === current ? road.b : road.b === current ? road.a : undefined; if (!next) continue;
      const seconds = roadDistance(road) / (road.speed / 3.6); const candidate = (costs.get(current) ?? Infinity) + seconds * (safe ? 1 + road.risk * 7 : 1);
      if (candidate < (costs.get(next) ?? Infinity)) { costs.set(next, candidate); previous.set(next, { place: current, road }); open.add(next); }
    }
  }
  const routeRoads: Road[] = []; const places: Place[] = [finish]; let cursor = finish;
  while (cursor !== start) { const step = previous.get(cursor); if (!step) return { places: [start], routeRoads: [] }; routeRoads.unshift(step.road); cursor = step.place; places.unshift(cursor); }
  return { places, routeRoads };
}

function route(mode: "FASTEST" | "SAFEST", frame: NowcastFrame, closed: boolean, origin: Coordinate, destination: Coordinate): RouteResult {
  const path = findRoads(closest(origin), closest(destination), mode === "SAFEST", closed); const totalDistance = path.routeRoads.reduce((sum, road) => sum + roadDistance(road), 0); const duration = path.routeRoads.reduce((sum, road) => sum + roadDistance(road) / (road.speed / 3.6), 0); const routeRisk = totalDistance ? path.routeRoads.reduce((sum, road) => sum + road.risk * roadDistance(road), 0) / totalDistance : 0;
  return { id: `demo-${mode.toLowerCase()}-${closed ? "rerouted" : "normal"}`, mode, status: path.routeRoads.length ? "ROUTE_FOUND" : "NO_SAFE_ROUTE", geometry: { type: "LineString", coordinates: path.places.map((place) => [...points[place]]) }, distance_m: totalDistance, duration_seconds: duration, risk_score: routeRisk,
    road_segments: path.routeRoads.map((road) => ({ id: road.id, physical_segment_id: road.id, name: road.name, highway_class: road.speed > 40 ? "trunk" : road.speed > 34 ? "primary" : "secondary", length_m: roadDistance(road), speed_kph: road.speed, speed_source: "SIMULATED class default", flood_risk: road.risk, bridge: road.bridge ?? false })), warnings: path.routeRoads.filter((road) => road.risk >= .75).map((road) => `${road.name} has critical modelled flood risk.`), explanation: [{ type: mode === "SAFEST" ? "LOWER_RISK" : "FASTEST", message: mode === "SAFEST" ? "Minimizes combined travel-time and modelled flood-risk cost." : "Minimizes estimated travel time on the simulated topology.", source: "MODELLED_DEMO", risk_level: routeRisk > .55 ? "HIGH" : routeRisk > .3 ? "MODERATE" : "LOW" }], frame, provenance: { source: "SIMULATED_DEMO", topology: "DETERMINISTIC_FIXTURE" }, data_freshness: { state: "SIMULATED", evaluated_at: new Date().toISOString() } };
}

export function demoComparison(frame: NowcastFrame, closed = false, origin: Coordinate = { lat: points.Kalanki[1], lon: points.Kalanki[0] }, destination: Coordinate = { lat: points.Thapathali[1], lon: points.Thapathali[0] }): RouteComparison { const fastest = route("FASTEST", frame, closed, origin, destination); const safest = route("SAFEST", frame, closed, origin, destination); return { fastest, safest, comparison: { distance_delta_m: safest.distance_m - fastest.distance_m, duration_delta_seconds: safest.duration_seconds - fastest.duration_seconds, risk_reduction: Math.max(0, fastest.risk_score - safest.risk_score) } }; }

export function demoRiskGrid(frame: NowcastFrame): RiskGrid { const cells = [[85.288,27.681,.42],[85.294,27.681,.78],[85.3,27.685,.88],[85.306,27.689,.61],[85.312,27.689,.34]]; return { type: "FeatureCollection", features: cells.map(([x,y,r], index) => ({ type: "Feature", id: `${frame}-${index}`, properties: { risk_score: Math.min(1, r * (frame.startsWith("+") ? 1.12 : frame.startsWith("-") ? .7 : 1)), risk_level: r > .75 ? "CRITICAL" : r > .55 ? "HIGH" : "MODERATE", frame, source_category: "MODELLED" }, geometry: { type: "Polygon", coordinates: [[[x,y],[x+.007,y],[x+.007,y+.004],[x,y+.004],[x,y]]] } })), metadata: { frame, cell_size_m: 400, source: "MODELLED_DEMO", missing_factors: ["station_signal", "river_proximity"], disclaimer: "Prototype susceptibility grid; not actual flood extent, depth, or an official flood map." } }; }

export function nearestPreset(point: Coordinate) { return demoRoutingContext.presets.reduce((best, current) => Math.hypot(current.lat-point.lat,current.lon-point.lon) < Math.hypot(best.lat-point.lat,best.lon-point.lon) ? current : best); }
