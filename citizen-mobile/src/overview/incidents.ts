/** Single public problems at street zoom (GET /public/incidents), and one problem's page. Pure helpers. */
export type PublicStep =
  | "reported"
  | "combined"
  | "verified"
  | "acknowledged"
  | "assigned"
  | "work_started"
  | "resolved"
  | "confirmed_by_reporter"
  | "reopened";

export interface PublicPin {
  id: string;
  report_category: string;
  latitude: number | null;
  longitude: number | null;
  status: string;
  report_count: number;
  severity_band: string;
}
export interface PublicPins {
  too_large: boolean;
  incidents: PublicPin[];
}
export interface PublicIncident {
  id: string;
  report_category: string;
  place_name: string | null;
  latitude: number | null;
  longitude: number | null;
  report_count: number;
  status: string;
  timeline: { step: PublicStep; at: string }[];
  responsible_office: { name: string; confirmed: boolean } | null;
  due_at: string | null;
  public_notes: { at: string; text: string }[];
  photos: { url: string }[];
  after_photo: { url: string } | null;
  summary: { kind: "auto-summary"; text: string };
}

/** [west, south, east, north]. */
export type Box = [number, number, number, number];
/** The widest box the server answers for; wider gets "too_large". */
export const MAX_BOX_M = 2000;

export function boxMetres([west, south, east, north]: Box) {
  const middle = ((south + north) / 2) * (Math.PI / 180);
  return { width: (east - west) * 111_320 * Math.cos(middle), height: (north - south) * 110_540 };
}
export const boxIsStreetLevel = (box: Box) => {
  const { width, height } = boxMetres(box);
  return Math.max(width, height) <= MAX_BOX_M;
};
/** A steady key for a box (about 100 m), so a small pan does not fetch again. */
export const boxKey = (box: Box) => box.map((n) => n.toFixed(3)).join(",");

/** Green once fixed, else by how serious it looks. */
export function pinColour(pin: Pick<PublicPin, "status" | "severity_band">): string {
  if (pin.status === "RESOLVED") return "#2f9e44";
  return pin.severity_band === "high" ? "#d92d3a" : pin.severity_band === "medium" ? "#e8590c" : "#d19a00";
}

/** The pin for the map; pins without a position are left out. */
export function mapPins(pins: PublicPin[]) {
  return pins
    .filter((p) => p.latitude !== null && p.longitude !== null)
    .map((p) => ({ id: p.id, lat: p.latitude as number, lon: p.longitude as number, color: pinColour(p) }));
}
