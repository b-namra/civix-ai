/** The municipality choices on the sign-up form, and the guess from the phone's location. */
import type { TranslationKey } from "../i18n";

export interface MunicipalityChoice {
  code: string;
  name: string;
}
export interface Point {
  latitude: number;
  longitude: number;
}
type Fetch = typeof fetch;

/** "Kathmandu Metropolitan City" -> "Kathmandu". */
export function shortMunicipalityName(name: string): string {
  const short = name.replace(/\s+(Sub-Metropolitan City|Metropolitan City|Rural Municipality|Municipality)$/i, "").trim();
  return short || name;
}

async function getJson<T>(url: string, fetchImpl: Fetch, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl(url, { headers: { Accept: "application/json" }, signal: controller.signal });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return (await response.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * The municipalities the server knows. There is no list endpoint, so this reads the `areas` of
 * the public /overview, without its road layer (the slow part).
 */
export async function fetchMunicipalities(
  apiUrl: string,
  fetchImpl: Fetch = (...args) => fetch(...args),
  timeoutMs = 20_000,
): Promise<MunicipalityChoice[]> {
  const body = await getJson<{ areas?: { municipality: MunicipalityChoice | null }[] }>(
    `${apiUrl}/overview?include_layer=false&window=24h`,
    fetchImpl,
    timeoutMs,
  );
  const seen = new Set<string>();
  const out: MunicipalityChoice[] = [];
  for (const area of body.areas ?? []) {
    const m = area.municipality;
    if (m && !seen.has(m.code)) {
      seen.add(m.code);
      out.push({ code: m.code, name: m.name });
    }
  }
  return out.sort((a, b) => shortMunicipalityName(a.name).localeCompare(shortMunicipalityName(b.name)));
}

export function distanceM(a: Point, b: Point): number {
  const rad = Math.PI / 180;
  const h =
    Math.sin(((b.latitude - a.latitude) * rad) / 2) ** 2 +
    Math.cos(a.latitude * rad) * Math.cos(b.latitude * rad) * Math.sin(((b.longitude - a.longitude) * rad) / 2) ** 2;
  return 2 * 6_371_000 * Math.asin(Math.sqrt(h));
}

/** Farther than this from every municipality centre, we do not guess. */
export const MAX_GUESS_M = 15_000;

export function nearestMunicipality(at: Point, centres: { code: string; at: Point }[]): string | null {
  let best: { code: string; d: number } | null = null;
  for (const c of centres) {
    const d = distanceM(at, c.at);
    if (!best || d < best.d) best = { code: c.code, d };
  }
  return best && best.d <= MAX_GUESS_M ? best.code : null;
}

/** Each municipality's centre comes from a place search by its name; the nearest to the phone wins. */
export async function guessMunicipality(
  apiUrl: string,
  at: Point,
  choices: MunicipalityChoice[],
  fetchImpl: Fetch = (...args) => fetch(...args),
): Promise<string | null> {
  const centres = await Promise.all(
    choices.map(async (m) => {
      try {
        const q = new URLSearchParams({
          q: shortMunicipalityName(m.name),
          limit: "1",
          lat: at.latitude.toFixed(5),
          lon: at.longitude.toFixed(5),
        });
        const found = await getJson<{ lat: number; lon: number }[]>(`${apiUrl}/places/search?${q}`, fetchImpl, 10_000);
        return found[0] ? { code: m.code, at: { latitude: found[0].lat, longitude: found[0].lon } } : null;
      } catch {
        return null;
      }
    }),
  );
  return nearestMunicipality(at, centres.filter((c): c is { code: string; at: Point } => c !== null));
}

/** Usernames are 3 to 64 letters, digits, dot, dash or underscore. Returns the words key of the problem, or null. */
export function usernameProblem(raw: string): TranslationKey | null {
  const name = raw.trim();
  if (!name) return null;
  if (/\s/.test(name)) return "usernameSpaces";
  if (!/^[A-Za-z0-9_.-]+$/.test(name)) return "usernameChars";
  if (name.length < 3) return "usernameShort";
  if (name.length > 64) return "usernameLong";
  return null;
}
