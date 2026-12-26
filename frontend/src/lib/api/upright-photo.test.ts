import { afterEach, describe, expect, it, vi } from "vitest";
import { uprightPhoto } from "./upright-photo";

afterEach(() => vi.unstubAllGlobals());

describe("uprightPhoto", () => {
  it("leaves PNGs alone", async () => {
    const png = new File([new Uint8Array([137, 80, 78, 71])], "a.png", { type: "image/png" });
    expect(await uprightPhoto(png)).toBe(png);
  });
  it("sends the original if the browser cannot redraw the photo", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn().mockRejectedValue(new Error("broken")));
    const jpeg = new File([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], "a.jpg", { type: "image/jpeg" });
    expect(await uprightPhoto(jpeg)).toBe(jpeg);
  });
  it("asks the browser to apply the photo's rotation", async () => {
    const close = vi.fn();
    const bitmap = { width: 540, height: 720, close };
    const make = vi.fn().mockResolvedValue(bitmap);
    vi.stubGlobal("createImageBitmap", make);
    const drawImage = vi.fn();
    const original = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation((tag: string) => {
      const el = original(tag);
      if (tag === "canvas") {
        Object.assign(el, { getContext: () => ({ drawImage }), toBlob: (cb: (b: Blob) => void) => cb(new Blob(["x"], { type: "image/jpeg" })) });
      }
      return el;
    });
    const jpeg = new File([new Uint8Array([0xff, 0xd8])], "Portrait.JPEG", { type: "image/jpeg" });
    const out = await uprightPhoto(jpeg);
    expect(make).toHaveBeenCalledWith(jpeg, { imageOrientation: "from-image" });
    expect(drawImage).toHaveBeenCalledWith(bitmap, 0, 0, 540, 720);
    expect(out.name).toBe("Portrait.jpg");
    expect(out.type).toBe("image/jpeg");
    expect(close).toHaveBeenCalled();
  });
});
