import { apiRequest } from "./http";
import { searchPlaces } from "./places";
import type { Coordinate } from "@/types/routing";

export interface MunicipalityChoice { code: string; name: string; name_ne?: string; wards?: number }

/** "Kathmandu Metropolitan City" -> "Kathmandu", for a short list. */
export function shortMunicipalityName(name: string): string {
  const short = name.replace(/\s+(Sub-Metropolitan City|Metropolitan City|Rural Municipality|Municipality)$/i, "").trim();
  return short || name;
}

/** GET /municipalities: public, every municipality by name. Sign-up sends the `code`. */
export async function listMunicipalities(signal?: AbortSignal): Promise<MunicipalityChoice[]> {
  const rows = await apiRequest<Array<{ code: string; name: string; name_ne?: string; wards?: number }>>("/municipalities", { signal: signal ?? AbortSignal.timeout(15_000) });
  return rows.map((m) => ({ code: m.code, name: m.name, name_ne: m.name_ne, wards: m.wards })).sort((a, b) => shortMunicipalityName(a.name).localeCompare(shortMunicipalityName(b.name)));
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
