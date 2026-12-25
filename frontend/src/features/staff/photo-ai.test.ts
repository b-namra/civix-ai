import { describe, expect, it } from "vitest";
import { boxStyle, damageLabel, percent } from "./photo-ai";

describe("photo AI display", () => {
  it("places a box by its 0-1 fractions", () => {
    expect(boxStyle([0.37, 0.3881, 0.4811, 0.4632])).toEqual({ left: "37.00%", top: "38.81%", width: "11.11%", height: "7.51%" });
  });
  it("clamps boxes to the photo and drops broken ones", () => {
    expect(boxStyle([-0.1, 0.5, 1.2, 1])).toEqual({ left: "0.00%", top: "50.00%", width: "100.00%", height: "50.00%" });
    expect(boxStyle([0.5, 0.5, 0.4, 0.6])).toBeNull();
    expect(boxStyle([0.1, 0.2])).toBeNull();
    expect(boxStyle([0.1, Number.NaN, 0.3, 0.4])).toBeNull();
  });
  it("names damage in both languages and shows confidence as a percentage", () => {
    expect(damageLabel("pothole", "en")).toBe("Pothole");
    expect(damageLabel("crack", "ne")).toBe("चर्केको सडक");
    expect(damageLabel("alligator_crack", "en")).toBe("Alligator crack");
    expect(percent(0.5953)).toBe("60%");
  });
});

import { photoView } from "./photo-ai";
import { allPhotos, type PhotoAi } from "@/lib/api/staff-photos";

const pothole = { class: "pothole", category: "road_damage", confidence: 0.81, box: [0.1, 0.4, 0.3, 0.6], media_asset_id: "a" };
const twoPhotos: PhotoAi = {
  status: "assessed", photos: 3, model_version: "m1", detections: [pothole],
  per_photo: [
    { media_asset_id: "b", position: 1, status: "assessed", road_condition: null, detections: [] },
    { media_asset_id: "a", position: 0, status: "assessed", road_condition: "DIFFICULT", detections: [pothole] },
  ],
};

describe("photo AI per photo", () => {
  it("gives each photo its own boxes or nothing found", () => {
    expect(photoView(twoPhotos, "a")).toEqual({ status: "assessed", detections: [pothole], road_condition: "DIFFICULT", model_version: "m1" });
    expect(photoView(twoPhotos, "b")).toMatchObject({ status: "assessed", detections: [] });
  });
  it("says still checking for a photo with no entry", () => {
    expect(photoView(twoPhotos, "c")).toMatchObject({ status: "pending", detections: [] });
  });
  it("never puts combined boxes on another photo", () => {
    const old: PhotoAi = { status: "assessed", photos: 2, detections: [pothole, { ...pothole, media_asset_id: undefined }] };
    expect(photoView(old, "a")?.detections).toEqual([pothole]);
    expect(photoView(old, "b")).toMatchObject({ status: "pending", detections: [] });
  });
  it("says off when photo AI is off", () => {
    expect(photoView({ status: "not_assessed", photos: 1, reason: "x" }, "a")?.status).toBe("not_assessed");
  });
  it("orders photos by their position in the report", () => {
    const photo = (id: string) => ({ media_asset_id: id, url: null, mime_type: "image/jpeg", shown_publicly: false });
    const list = allPhotos([{ observation_id: "o", description: null, photos: [photo("b"), photo("c"), photo("a")], photo_ai: twoPhotos }]);
    expect(list.map((p) => p.media_asset_id)).toEqual(["a", "b", "c"]);
  });
});
