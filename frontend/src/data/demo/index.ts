import type { CivixDataset, EnvironmentMetric, Facility, Incident, Observation, Provenance, Severity } from "@/types";

const now = Date.now();
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();
const source = (provider: string, minutes: number, confidence = 0.9, transformation?: string): Provenance => ({
  provider,
  observedAt: ago(minutes),
  fetchedAt: ago(Math.max(1, minutes - 1)),
  freshness: minutes < 15 ? "live" : minutes < 60 ? "fresh" : "stale",
  confidence,
  transformation,
});

const incident = (
  id: string,
  title: string,
  category: string,
  locationName: string,
  latitude: number,
  longitude: number,
  severity: Severity,
  minutes: number,
  status: string,
  summary: string,
  observations: number,
  riskFactors: string[],
): Incident => ({
  id, title, category, locationName, location: { latitude, longitude }, severity,
  severityScore: { critical: 0.96, high: 0.82, moderate: 0.61, low: 0.34, informational: 0.12 }[severity],
  priorityScore: severity === "critical" ? 0.94 : severity === "high" ? 0.81 : 0.56,
  confidence: 0.88, firstDetected: ago(minutes + 24), updatedAt: ago(minutes), observationCount: observations,
  status, summary, assignedAuthority: severity === "critical" ? "Kathmandu Metro EOC" : undefined,
  affectedInfrastructure: category.includes("FLOOD") ? ["Bagmati corridor road", "Teku bridge approach"] : ["Urban road network"],
  nearbyFacilities: category.includes("FLOOD") ? ["Teku Hospital · 620 m", "Nepal Red Cross · 1.1 km"] : ["Ward response post · 480 m"],
  riskFactors,
  provenance: source("Civix correlation engine", minutes, 0.88, "Correlated from independent normalized observations within 180 m / 30 min."),
  timeline: [
    { id: `${id}-1`, timestamp: ago(minutes + 24), title: "Initial observation received", source: "Field report", kind: "observed" },
    { id: `${id}-2`, timestamp: ago(minutes + 19), title: "Second signal correlated", source: "Civix correlation engine", kind: "derived" },
    { id: `${id}-3`, timestamp: ago(minutes + 16), title: "Incident created", source: "Civix incident service", kind: "derived" },
    { id: `${id}-4`, timestamp: ago(minutes + 9), title: "GIS context resolved", detail: "Road and critical facility proximity attached", source: "PostGIS context service", kind: "derived" },
    { id: `${id}-5`, timestamp: ago(minutes), title: "Operational state updated", source: "Civix state service", kind: "derived" },
  ],
  verificationState: status === "UNVERIFIED" ? "AI_PROVISIONAL" : status === "ACKNOWLEDGED" ? "COMMUNITY_REPORTED" : "VERIFIED",
  publicState: status === "UNVERIFIED" ? "AI_PROVISIONAL" : status === "ACKNOWLEDGED" ? "COMMUNITY_REPORTED" : "VERIFIED_PUBLIC",
  ward: locationName.includes("Lalitpur") ? "Lalitpur Ward 3" : locationName.includes("Teku") ? "Kathmandu Ward 12" : locationName.includes("Kalanki") ? "Kathmandu Ward 14" : "Kathmandu Metropolitan Area",
  road: category.includes("FLOOD") ? "Bagmati Corridor Road" : category.includes("ROAD") ? "Araniko Highway" : "Municipal road network",
  aiAssessment: { classification: category, confidence: 0.88, characteristics: riskFactors, uncertainty: observations < 4 ? "Limited independent evidence" : "Location extent may change with new reports", modelVersion: "civix-vision-0.3.0" },
  evidence: [
    { id: `${id}-e1`, kind: "photo", source: "Citizen observation", timestamp: ago(minutes + 20), verification: "Privacy-redacted public media" },
    { id: `${id}-e2`, kind: "official", source: "Municipal officer", timestamp: ago(minutes + 8), verification: status === "UNVERIFIED" ? "Awaiting review" : "Source verified" },
  ],
  assignment: severity === "critical" ? { team: "Ward rapid response", dueAt: ago(-26), notes: "Confirm access and place temporary barriers." } : undefined,
  roadImpact: ["FLOOD", "ROAD_OBSTRUCTION", "LANDSLIDE", "WATERLOGGING"].includes(category) ? { state: severity === "critical" ? "CLOSED" : severity === "high" ? "DISRUPTED" : "CAUTION", segments: [category.includes("FLOOD") ? "Bagmati corridor southbound" : locationName], addedMinutes: severity === "critical" ? 14 : 7, confidence: 0.84 } : undefined,
});

export const demoIncidents: Incident[] = [
  incident("CIV-KTM-2401", "Flooding detected", "FLOOD", "Teku, Kathmandu", 27.6924, 85.3006, "critical", 4, "VERIFIED", "Multiple observed signals indicate carriageway flooding near the Bagmati corridor. River level and rainfall are elevated.", 8, ["Sustained rainfall", "Elevated river level", "Low-lying road segment"]),
  incident("CIV-KTM-2402", "Road obstruction", "ROAD_OBSTRUCTION", "Koteshwor", 27.6787, 85.3498, "high", 11, "ACKNOWLEDGED", "A disabled heavy vehicle is obstructing two westbound lanes and slowing emergency access.", 5, ["Peak-hour traffic", "Restricted emergency access"]),
  incident("CIV-KTM-2403", "Water-level anomaly", "WATERLOGGING", "Bagmati Corridor", 27.6854, 85.3152, "moderate", 23, "UNVERIFIED", "Sensor readings show a rapid rise above the rolling baseline. Field confirmation is pending.", 3, ["Rapid rise", "Upstream precipitation"]),
  incident("CIV-KTM-2404", "Slope movement signal", "LANDSLIDE", "Chandragiri edge", 27.6817, 85.2279, "high", 36, "VERIFIED", "Ground movement and rainfall thresholds indicate localized slope instability near a feeder road.", 6, ["Saturated soil", "Steep terrain", "Road exposure"]),
  incident("CIV-KTM-2405", "Intersection congestion", "OTHER", "Kalanki", 27.6931, 85.2811, "moderate", 7, "IN_PROGRESS", "Travel speed is below 18% of the daily baseline on two approaches.", 12, ["Signal delay", "Diversion traffic"]),
  incident("CIV-KTM-2406", "Feeder line disruption", "INFRASTRUCTURE_DAMAGE", "Lalitpur Ward 3", 27.6711, 85.3154, "low", 52, "ASSIGNED", "A localized utility interruption is affecting a small set of public facilities.", 4, ["Utility maintenance"]),
];

export const demoObservations: Observation[] = demoIncidents.flatMap((item, index) => [
  {
    id: `OBS-${2410 + index}`, timestamp: ago(3 + index * 7), source: index % 2 ? "Municipal officer" : "IoT sensor network",
    type: index % 2 ? "FIELD_REPORT" : "SENSOR_READING", locationName: item.locationName,
    location: item.location, confidence: 0.82 + index * 0.02, linkedIncident: item.id,
    indicator: index % 2 ? item.title : `${item.category} threshold exceeded`, normalized: true,
    provenance: source(index % 2 ? "Kathmandu field operations" : "Civix sensor gateway", 3 + index * 7, 0.86, "Normalized to the canonical observation taxonomy."),
  },
]);

export const demoFacilities: Facility[] = [
  ["FAC-01", "Bir Hospital", "hospital", "Kanti Path", 27.7056, 85.3130, "operational", "Primary access clear"],
  ["FAC-02", "Kathmandu Fire Brigade", "fire", "Basantapur", 27.7043, 85.3065, "operational", "2 routes available"],
  ["FAC-03", "Teku Hospital", "hospital", "Teku", 27.6951, 85.3012, "limited", "Southern approach affected"],
  ["FAC-04", "Koteshwor Police Circle", "police", "Koteshwor", 27.6798, 85.3485, "operational", "Westbound delay 12 min"],
  ["FAC-05", "Red Cross Emergency Center", "evacuation", "Kalimati", 27.6982, 85.2940, "operational", "Capacity available"],
  ["FAC-06", "Bagmati Bridge", "bridge", "Thapathali", 27.6894, 85.3182, "operational", "Monitored"],
].map(([id, name, type, locationName, latitude, longitude, status, access]) => ({
  id: id as string, name: name as string, type: type as Facility["type"], locationName: locationName as string,
  location: { latitude: latitude as number, longitude: longitude as number }, status: status as Facility["status"], access: access as string,
  nearbyIncidentIds: [], provenance: source("OpenStreetMap / Civix GIS", 144, 0.94, "Persisted PostGIS feature; operational status is demo data."),
}));

const metrics = (items: [string, string, string, Severity, string][], provider: string): EnvironmentMetric[] => items.map(([label, value, trend, status, kind], i) => ({
  id: `${provider}-${i}`, label, value, trend, status, kind: kind as EnvironmentMetric["kind"], provenance: source(provider, 6 + i * 3, 0.91),
}));

export const demoDataset: CivixDataset = {
  incidents: demoIncidents,
  observations: demoObservations,
  facilities: demoFacilities,
  weather: metrics([["Precipitation", "18.4 mm/h", "↑ 22% in 30 min", "high", "observed"], ["Temperature", "21.8 °C", "Stable", "informational", "observed"], ["Humidity", "91%", "↑ 4%", "moderate", "observed"], ["Rainfall outlook", "Heavy · 2h", "Model guidance", "high", "prediction"]], "Open-Meteo persisted snapshot"),
  hydrology: metrics([["Bagmati · Teku", "4.82 m", "↑ 0.31 m/h", "critical", "observed"], ["Bishnumati", "2.41 m", "↑ 0.08 m/h", "moderate", "observed"], ["Threshold margin", "0.28 m", "Narrowing", "high", "derived"]], "DHM normalized snapshot"),
  hazards: metrics([["Urban flood risk", "High", "Southern corridor", "high", "derived"], ["Landslide watch", "Elevated", "Western valley edge", "moderate", "prediction"], ["Seismic alerts", "None", "No active signals", "informational", "observed"]], "BIPAD persisted feed"),
  traffic: metrics([["Koteshwor westbound", "12 km/h", "↓ 64% baseline", "high", "observed"], ["Kalanki junction", "9 km/h", "Severe delay", "high", "observed"], ["Ring Road average", "31 km/h", "↓ 11% baseline", "moderate", "derived"]], "Civix traffic adapter"),
  fetchedAt: ago(1), demo: true,
  heatCells: [
    ["teku", "Teku–Bagmati corridor", 27.6924, 85.3006, 0.91, 0.94, 0.86, 0.96, ["CIV-KTM-2401", "CIV-KTM-2403"]],
    ["kalanki", "Kalanki", 27.6931, 85.2811, 0.67, 0.74, 0.63, 0.51, ["CIV-KTM-2405"]],
    ["koteshwor", "Koteshwor", 27.6787, 85.3498, 0.76, 0.82, 0.38, 0.22, ["CIV-KTM-2402"]],
    ["chandragiri", "Chandragiri edge", 27.6817, 85.2279, 0.72, 0.81, 0.73, 0.34, ["CIV-KTM-2404"]],
  ].map(([id, name, latitude, longitude, pressure, priority, rainfall, water, incidentIds]) => ({
    id: id as string, name: name as string, center: { latitude: latitude as number, longitude: longitude as number }, pressure: pressure as number, priority: priority as number, rainfall: rainfall as number, water: water as number, updatedAt: ago(2), incidentIds: incidentIds as string[],
    components: [
      { label: "Incident severity", value: pressure as number, explanation: "Highest current severity among contributing public and operational incidents." },
      { label: "Evidence confidence", value: 0.84, explanation: "Weighted by independent observations and verification state." },
      { label: "Road disruption", value: priority as number, explanation: "Accessibility and network importance contribution." },
      { label: "Recency", value: 0.93, explanation: "Recent evidence carries more weight and decays over time." },
    ],
  })),
};
