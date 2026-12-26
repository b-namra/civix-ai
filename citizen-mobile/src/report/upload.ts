/** Photo upload: ask for a signed link, PUT the bytes, then have the server check them. */
import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { HttpError } from "./queue";

export type ApiRequest = <T>(path: string, init?: RequestInit) => Promise<T>;

/** A failed API answer as an HttpError, keeping `detail.code` and a readable message. */
export async function errorFrom(response: Response): Promise<HttpError> {
  let message = "";
  let code: string | undefined;
  let messageNe: string | undefined;
  try {
    const { detail } = (await response.json()) as {
      detail?: string | { code?: string; message?: string; message_ne?: string };
    };
    if (typeof detail === "string") message = detail;
    else if (detail) {
      message = detail.message ?? "";
      code = detail.code;
      messageNe = detail.message_ne;
    }
  } catch {
    /* no JSON body */
  }
  return new HttpError(response.status, message, code, messageNe);
}

/**
 * Upload an already cleaned photo and return its media asset id. The id is only returned
 * once `/complete` accepted the file, so a retry never reuses an unchecked or deleted one.
 */
export async function uploadPhoto(
  bytes: Uint8Array,
  mimeType: string,
  request: ApiRequest,
  put: typeof fetch = fetch,
): Promise<string> {
  const started = await request<{
    media_asset_id: string;
    upload_url: string;
    required_content_type: string;
  }>("/media/uploads", {
    method: "POST",
    body: JSON.stringify({
      mime_type: mimeType,
      size_bytes: bytes.byteLength,
      integrity_sha256: bytesToHex(sha256(bytes)),
    }),
  });
  // Exactly these bytes: the signed link also fixes Content-Length.
  const body = bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  ) as ArrayBuffer;
  const response = await put(started.upload_url, {
    method: "PUT",
    headers: { "Content-Type": started.required_content_type },
    body,
  });
  // A 403 here is usually an expired link: try again later with a new one.
  if (!response.ok) throw new HttpError(response.status === 403 ? 500 : response.status, "Upload failed");
  await request(`/media/uploads/${started.media_asset_id}/complete`, { method: "POST" });
  return started.media_asset_id;
}
