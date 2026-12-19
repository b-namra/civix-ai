/** How reports leave the phone and come back as status. A real API one and a clearly-labelled demo one. */
import { File } from "expo-file-system";
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { getAuthToken } from "../auth";
import { API_URL, DATA_MODE } from "./config";
import { demoMyReports } from "../data/demo";
import {
  HttpError,
  classifyFailure,
  type QueuedReport,
  type SendOutcome,
} from "./queue";
import { reportFromApi, type MineRow } from "./mapping";
import type { MyReport } from "./status";

export type Answer = "CONFIRMED" | "NOT_FIXED";

export interface ReportTransport {
  /** True when nothing is really sent anywhere. The screens say so. */
  readonly demo: boolean;
  send(report: QueuedReport, uploaded: (mediaAssetId: string) => void): Promise<SendOutcome>;
  fetchMine(): Promise<MyReport[]>;
  answer(incidentId: string, answer: Answer): Promise<void>;
}

export { API_URL, DATA_MODE };

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await getAuthToken();
  const response = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (!response.ok) {
    let detail = "";
    try {
      const body = (await response.json()) as { detail?: unknown };
      detail = typeof body.detail === "string" ? body.detail : "";
    } catch {
      /* no JSON body */
    }
    throw new HttpError(response.status, detail);
  }
  return response.json() as Promise<T>;
}

export const apiTransport: ReportTransport = {
  demo: false,
  async send(report, uploaded) {
    // Without a session the server would refuse the report anyway. Keep it on the phone.
    if (!(await getAuthToken())) return { kind: "sign_in" };
    try {
      let mediaAssetId = report.mediaAssetId;
      if (report.photo && !mediaAssetId) {
        mediaAssetId = await uploadPhoto(report.photo);
        uploaded(mediaAssetId);
      }
      const result = await request<{ observation_id: string; duplicate: boolean }>("/observations", {
        method: "POST",
        body: JSON.stringify({
          source_id: report.clientId,
          category_suggested: report.category,
          latitude: report.latitude,
          longitude: report.longitude,
          observed_at: report.observedAt,
          description: report.description || null,
          media_asset_ids: mediaAssetId ? [mediaAssetId] : [],
          raw_metadata: { client: "citizen-civix", gps_accuracy_m: report.accuracyM },
        }),
      });
      return { kind: "sent", observationId: result.observation_id };
    } catch (error) {
      return classifyFailure(error);
    }
  },
  async fetchMine() {
    return (await request<MineRow[]>("/observations/mine")).map(reportFromApi);
  },
  async answer(incidentId, answer) {
    await request(`/incidents/${incidentId}/reporter-response`, {
      method: "POST",
      body: JSON.stringify({ answer }),
    });
  },
};

/** Upload a photo that was already cleaned of hidden metadata. */
async function uploadPhoto(photo: { uri: string; mimeType: string }): Promise<string> {
  const bytes = await new File(photo.uri).bytes();
  const initialized = await request<{
    media_asset_id: string;
    upload_url: string;
    required_content_type: string;
  }>("/media/uploads", {
    method: "POST",
    body: JSON.stringify({
      mime_type: photo.mimeType,
      size_bytes: bytes.byteLength,
      integrity_sha256: bytesToHex(sha256(bytes)),
    }),
  });
  const body = bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  ) as ArrayBuffer;
  const response = await fetch(initialized.upload_url, {
    method: "PUT",
    headers: { "Content-Type": initialized.required_content_type },
    body,
  });
  if (!response.ok) throw new HttpError(response.status === 403 ? 500 : response.status, "Upload failed");
  return initialized.media_asset_id;
}

/** Demo mode: keeps everything in memory and never contacts a server. */
export function createDemoTransport(): ReportTransport {
  let reports: MyReport[] = demoMyReports.map((report) => ({ ...report }));
  return {
    demo: true,
    async send(report) {
      const observationId = `demo-${report.clientId}`;
      reports = [
        {
          observationId,
          clientId: report.clientId,
          category: report.category,
          description: report.description,
          latitude: report.latitude,
          longitude: report.longitude,
          observedAt: report.observedAt,
          receivedAt: new Date().toISOString(),
          incident: null,
        },
        ...reports,
      ];
      return { kind: "sent", observationId, demo: true };
    },
    async fetchMine() {
      return reports;
    },
    async answer(incidentId, answer) {
      reports = reports.map((report) => {
        const incident = report.incident;
        if (!incident || incident.id !== incidentId) return report;
        return {
          ...report,
          incident:
            answer === "CONFIRMED"
              ? { ...incident, confirmedByReporter: true, canRespond: false }
              : { ...incident, status: "REOPENED", resolvedAt: null, canRespond: false },
        };
      });
    },
  };
}

export const defaultTransport = (): ReportTransport =>
  DATA_MODE === "demo" ? createDemoTransport() : apiTransport;
