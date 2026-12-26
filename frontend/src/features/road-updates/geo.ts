import { updateTone } from "@/features/ride/road-tone";
import type { PublicRoadUpdate, RoadUpdate, SelectedStretch } from "@/types/road-updates";

/** Road updates as map lines, one feature per update, tagged with kind and status. */
export function updatesToFeatures(updates: Array<PublicRoadUpdate | RoadUpdate>): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: updates.map((u) => ({ type: "Feature", properties: { id: u.id, kind: u.kind, status: u.status, tone: updateTone(u) }, geometry: u.geometry })),
  };
}

export function selectionToFeatures(stretches: SelectedStretch[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: stretches.map((s) => ({ type: "Feature", properties: { id: s.stretch_id }, geometry: s.geometry })),
  };
}

const kathmandu = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kathmandu", hour: "2-digit", minute: "2-digit" });

/** Times are shown in Kathmandu time, whatever the viewer's computer is set to. */
export const formatWhen = (iso: string | null | undefined) => (iso ? kathmandu.format(new Date(iso)) : "not known");
export const formatClock = (iso: string | null | undefined) => (iso ? clock.format(new Date(iso)) : "—");
export const formatMinutes = (seconds: number) => `${Math.max(1, Math.round(seconds / 60))} min`;

/** datetime-local value (Kathmandu time, UTC+05:45) → ISO string with offset. */
export function localInputToIso(value: string): string | null {
  if (!value) return null;
  return new Date(`${value}:00+05:45`).toISOString();
}
/** ISO → datetime-local value in Kathmandu time. */
export function isoToLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const shifted = new Date(new Date(iso).getTime() + (5 * 60 + 45) * 60_000);
  return shifted.toISOString().slice(0, 16);
}
