import { apiRequest } from "./http";
import { searchPlaces } from "./places";
import type { Coordinate } from "@/types/routing";

export interface MunicipalityChoice { code: string; name: string }

/** "Kathmandu Metropolitan City" -> "Kathmandu", for a short list. */
export function shortMunicipalityName(name: string): string {
  const short = name.replace(/\s+(Sub-Metropolitan City|Metropolitan City|Rural Municipality|Municipality)$/i, "").trim();
  return short || name;
}

/**
 * The municipalities the server knows, by name. There is no list endpoint, so this reads the
 * `areas` of the public /overview (without the road layer, which is the slow part).
 */
export async function listMunicipalities(signal?: AbortSignal): Promise<MunicipalityChoice[]> {
  const body = await apiRequest<{ areas?: Array<{ municipality: MunicipalityChoice | null }> }>(
    "/overview?include_layer=false&window=24h", { signal: signal ?? AbortSignal.timeout(20_000) },
  );
  const seen = new Set<string>();
  const out: MunicipalityChoice[] = [];
  for (const area of body.areas ?? []) {
    const m = area.municipality;
    if (m && !seen.has(m.code)) { seen.add(m.code); out.push({ code: m.code, name: m.name }); }
  }
  return out.sort((a, b) => shortMunicipalityName(a.name).localeCompare(shortMunicipalityName(b.name)));
}

const EARTH_M = 6_371_000;
export function distanceM(a: Coordinate, b: Coordinate): number {
  const rad = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
  return 2 * EARTH_M * Math.asin(Math.sqrt(h));
}

/** Farther than this from every municipality centre, we do not guess. */
export const MAX_GUESS_M = 15_000;

/** The municipality whose centre is nearest to the person, or null when none is close. */
export function nearestMunicipality(at: Coordinate, centres: Array<{ code: string; at: Coordinate }>): string | null {
  let best: { code: string; d: number } | null = null;
  for (const c of centres) {
    const d = distanceM(at, c.at);
    if (!best || d < best.d) best = { code: c.code, d };
  }
  return best && best.d <= MAX_GUESS_M ? best.code : null;
}

/** Best guess of the person's municipality: each one's centre comes from a place search by its name. */
export async function guessMunicipality(at: Coordinate, choices: MunicipalityChoice[]): Promise<string | null> {
  const centres = await Promise.all(choices.map(async (m) => {
    try {
      const found = await searchPlaces(shortMunicipalityName(m.name), at);
      return found[0] ? { code: m.code, at: { lat: found[0].lat, lon: found[0].lon } } : null;
    } catch { return null; }
  }));
  return nearestMunicipality(at, centres.filter((c): c is { code: string; at: Coordinate } => c !== null));
}

/** Usernames are 3 to 64 letters, digits, dot, dash or underscore. Returns a plain-words problem, or null. */
export function usernameProblem(raw: string): string | null {
  const name = raw.trim();
  if (!name) return null;
  if (/\s/.test(name)) return "A username cannot have spaces. Use letters, numbers, dot, dash or underscore, for example asha_k.";
  if (!/^[A-Za-z0-9_.-]+$/.test(name)) return "Use only letters A to Z, numbers, dot, dash and underscore.";
  if (name.length < 3) return "A username needs at least 3 characters.";
  if (name.length > 64) return "A username can have at most 64 characters.";
  return null;
}
