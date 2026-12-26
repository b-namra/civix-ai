import serviceArea from "@/lib/service-area.json";
import { apiRequest } from "./http";
import { MAX_UPLOAD_BYTES, UPLOAD_TYPES, uploadMediaAsset } from "./client";
import { uprightPhoto } from "./upright-photo";
import { officialToken } from "./road-updates";
import { mediaCaptureEntry, type PhotoCapture } from "./capture";

/**
 * What a person can report. The first column is what they see; the second is the
 * category the backend understands (`IncidentCategory`). The picked tile is also kept
 * in `raw_metadata.picked`.
 */
export const REPORT_CATEGORIES = [
  { id: "road_damage", api: "ROAD_DAMAGE", en: "Road damage", ne: "सडक बिग्रेको" },
  { id: "garbage", api: "GARBAGE", en: "Garbage", ne: "फोहोर" },
  { id: "illegal_dumping", api: "ILLEGAL_DUMPING", en: "Illegal dumping", ne: "अवैध फोहोर फाल्ने" },
  { id: "waterlogging", api: "WATERLOGGING", en: "Waterlogging", ne: "जलभराव" },
  { id: "obstruction", api: "ROAD_OBSTRUCTION", en: "Road blocked", ne: "बाटो अवरुद्ध" },
  { id: "other", api: "OTHER", en: "Something else", ne: "अन्य" },
] as const;
export type ReportCategoryId = (typeof REPORT_CATEGORIES)[number]["id"];

export interface ReportInput {
  category: ReportCategoryId;
  latitude: number;
  longitude: number;
  description: string;
  photo: File | null;
  /** The photo, already uploaded while the form was being filled in. */
  mediaAssetId?: string;
  /** How, when and where the photo was taken (in-app camera), or nothing for a gallery photo. */
  capture?: PhotoCapture;
  /** Lets the server drop a repeat if the person taps Send twice. */
  clientId?: string;
}

export interface ReportResult {
  observationId: string;
  duplicate: boolean;
  /** What the server says about the road under the report, if it found one. */
  roadMessage: string | null;
  roadStatus: string | null;
}

/** True when the point is inside the ring (x = lon, y = lat), by the usual ray count. */
export function inRing(lon: number, lat: number, ring: readonly (readonly number[])[]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi = 0, yi = 0] = ring[i] ?? [];
    const [xj = 0, yj = 0] = ring[j] ?? [];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/**
 * Whether a point is outside the 18 municipalities Civix serves. The outline comes from the same
 * boundary files the server loads (frontend/scripts/build-service-area.py), widened by about 100 m
 * so the warning never fires for a point the server would accept. A hint only: the server decides.
 */
export const outsideServiceArea = (lat: number, lon: number): boolean =>
  !serviceArea.rings.some((ring) => inRing(lon, lat, ring));

export class ReportError extends Error {
  constructor(message: string, readonly kind: "sign_in" | "photo" | "other", readonly messageNe?: string, readonly code?: string) {
    super(message);
    this.name = "ReportError";
  }
}

/** Why a photo can't be used, or null if it is fine. Checked before anything is sent. */
export function photoProblem(file: File): string | null {
  if (!UPLOAD_TYPES.includes(file.type)) return "Choose a JPEG or PNG photo.";
  if (file.size > MAX_UPLOAD_BYTES) return "That photo is too large (25 MB at most).";
  return null;
}

/** Upload a report photo, with an error a person can act on. */
export async function uploadReportPhoto(file: File): Promise<string> {
  try { return await uploadMediaAsset(await uprightPhoto(file)); }
  catch (error) {
    const why = error instanceof Error && error.message ? ` (${error.message})` : "";
    throw new ReportError(`The photo could not be uploaded${why}. Check your connection and try again.`, "photo");
  }
}

interface ObservationAnswer {
  observation_id: string;
  duplicate: boolean;
  road_status: string | null;
  road_link?: { message?: string };
}

/** Upload the photo (if any), then send the report. Needs a signed-in account. */
export async function submitReport(input: ReportInput): Promise<ReportResult> {
  const token = officialToken.get();
  if (!token) throw new ReportError("Sign in to send a report.", "sign_in");
  const category = REPORT_CATEGORIES.find((c) => c.id === input.category) ?? REPORT_CATEGORIES[5];
  let mediaId: string | undefined = input.mediaAssetId;
  if (input.photo && !mediaId) mediaId = await uploadReportPhoto(input.photo);
  try {
    const answer = await apiRequest<ObservationAnswer>("/observations", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        source_id: input.clientId ?? crypto.randomUUID(),
        category_suggested: category.api,
        latitude: input.latitude,
        longitude: input.longitude,
        observed_at: new Date().toISOString(),
        description: input.description.trim() || null,
        media_asset_ids: mediaId ? [mediaId] : [],
        ...(mediaId ? { media_capture: [mediaCaptureEntry(mediaId, input.capture)], sent_later: false } : {}),
        raw_metadata: { client: "civix-web", picked: category.id },
      }),
    });
    return { observationId: answer.observation_id, duplicate: answer.duplicate, roadMessage: answer.road_link?.message ?? null, roadStatus: answer.road_status };
  } catch (error) {
    const status = (error as { status?: number }).status;
    if (status === 401) { officialToken.clear(); throw new ReportError("Your sign-in has ended. Sign in again to send the report.", "sign_in"); }
    if ((error as { code?: string }).code === "UPLOAD_REJECTED") throw new ReportError("The photo was rejected. Take it again.", "photo");
    const apiError = error as { code?: string; details?: { message_ne?: string } };
    throw new ReportError(error instanceof Error ? error.message : "The report could not be sent.", "other", apiError.details?.message_ne, apiError.code);
  }
}
