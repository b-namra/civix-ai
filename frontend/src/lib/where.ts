import type { Lang } from "@/lib/i18n";

export interface RoadName { name: string; name_en: string | null; name_ne: string | null; distance_m: number }
export interface Where {
  road: RoadName | null;
  near_road: RoadName | null;
  municipality: { code: string; name: string; name_ne: string | null } | null;
  /** `assigned` NEAREST: the point is in a gap between ward outlines and took the nearest ward within 300 m. */
  ward: { name: string; name_ne: string | null; number: number | null; assigned?: "IN_WARD" | "NEAREST" | string } | null;
}

/** The road's name in the reader's language. When the map has only one form, that one is shown as it is. */
export function roadText(road: RoadName, lang: Lang): string {
  return (lang === "ne" ? road.name_ne ?? road.name_en ?? road.name : road.name_en ?? road.name_ne ?? road.name);
}

/** "Kathmandu Metropolitan City ward 29", or the Nepali form. Empty when no area is known. */
export function areaText(where: Where, lang: Lang): string {
  const text = areaTextOnly(where, lang);
  return text && where.ward?.assigned === "NEAREST" ? `${text} (${lang === "ne" ? "नजिकको वडा" : "nearest ward"})` : text;
}

function areaTextOnly(where: Where, lang: Lang): string {
  const { municipality: m, ward: w } = where;
  if (lang === "ne") {
    if (w?.name_ne) return w.name_ne;
    const name = m?.name_ne ?? m?.name;
    return name ? (w?.number != null ? `${name} वडा नं. ${w.number}` : name) : "";
  }
  if (!m) return "";
  return w?.number != null ? `${m.name} ward ${w.number}` : m.name;
}

/**
 * Where a point is, in words: the road it is on; or "Near <nearest named road>" with the area.
 * Returns null when the map holds nothing to say, so the caller can show its own plain text.
 */
export function whereText(where: Where | undefined, lang: Lang): { main: string; area: string } | null {
  if (!where) return null;
  const area = areaText(where, lang);
  if (where.road) return { main: roadText(where.road, lang), area };
  if (where.near_road) {
    const near = roadText(where.near_road, lang);
    return { main: lang === "ne" ? `${near} नजिक` : `Near ${near}`, area };
  }
  return area ? { main: area, area: "" } : null;
}

/** One line for a list row: "Kanti Path · Kathmandu Metropolitan City ward 29". */
export function whereLine(where: Where | undefined, lang: Lang): string | null {
  const text = whereText(where, lang);
  return text ? [text.main, text.area].filter(Boolean).join(" · ") : null;
}

export const coordinateText = (lat: number, lon: number): string => `${lat.toFixed(4)}, ${lon.toFixed(4)}`;

const NE_DIGITS = "०१२३४५६७८९";
const neNumber = (n: number) => String(n).replace(/[0-9]/g, (d) => NE_DIGITS[Number(d)] ?? d);

/**
 * Which municipality (and ward) a report at this point goes to, from the same boundaries the server
 * uses to route it. "before": "This will go to Nagarjun Municipality, ward 3"; "after": "Sent to …".
 * Null when the point is in no known municipality.
 */
export function destinationText(where: Where | undefined, lang: Lang, when: "before" | "after"): string | null {
  const m = where?.municipality;
  if (!m) return null;
  const n = where?.ward?.number;
  if (lang === "ne") {
    const place = `${m.name_ne ?? m.name}${n != null ? `, वडा नं. ${neNumber(n)}` : ""}`;
    return when === "before" ? `यो रिपोर्ट ${place} मा जानेछ` : `${place} मा पठाइयो`;
  }
  const place = `${m.name}${n != null ? `, ward ${n}` : ""}`;
  return when === "before" ? `This will go to ${place}` : `Sent to ${place}`;
}
