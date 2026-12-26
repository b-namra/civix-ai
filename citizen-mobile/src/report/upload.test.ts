import { describe, expect, it } from "vitest";
import { classifyFailure } from "./queue";
import { errorFrom, uploadPhoto, type ApiRequest } from "./upload";

const bytes = new Uint8Array([0xff, 0xd8, 0xff, 0xe0]);
const answer = (status: number, detail: unknown) =>
  new Response(JSON.stringify({ detail }), { status });

function fakes(complete: () => Response | null = () => null) {
  const steps: string[] = [];
  const request = (async (path: string) => {
    steps.push(path);
    if (!path.endsWith("/complete"))
      return { media_asset_id: "m1", upload_url: "http://s3/put", required_content_type: "image/jpeg" };
    const failed = complete();
    if (failed) throw await errorFrom(failed);
    return { media_asset_id: "m1", state: "UPLOADED", reason: null };
  }) as ApiRequest;
  const put = (async () => {
    steps.push("PUT");
    return new Response(null, { status: 200 });
  }) as unknown as typeof fetch;
  return { steps, request, put };
}

describe("photo upload", () => {
  it("asks for a link, uploads, then completes, in that order", async () => {
    const api = fakes();
    expect(await uploadPhoto(bytes, "image/jpeg", api.request, api.put)).toBe("m1");
    expect(api.steps).toEqual(["/media/uploads", "PUT", "/media/uploads/m1/complete"]);
  });

  it("gives no id for a rejected file, and the report is not retried forever", async () => {
    const api = fakes(() => answer(422, { code: "UPLOAD_REJECTED", reason: "SIZE_MISMATCH", message: "Deleted." }));
    const error = await uploadPhoto(bytes, "image/jpeg", api.request, api.put).catch((e: unknown) => e);
    expect(classifyFailure(error)).toEqual({ kind: "rejected", reason: "Deleted." });
  });

  it("tries again later when the file had not arrived", async () => {
    const api = fakes(() => answer(409, { code: "NOT_UPLOADED", message: "Upload the file first." }));
    const error = await uploadPhoto(bytes, "image/jpeg", api.request, api.put).catch((e: unknown) => e);
    expect(classifyFailure(error).kind).toBe("retry");
  });
});
