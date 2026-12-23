import { expect, it } from "vitest";
import { drawing } from "./area-picker";

it("draws nothing for no corners, a line for two and a closed area for three or more", () => {
  expect(drawing([]).line.features).toHaveLength(0);
  expect(drawing([[85.3, 27.7]]).dots.features).toHaveLength(1);
  expect(drawing([[85.3, 27.7], [85.31, 27.7]]).fill.features).toHaveLength(0);
  const three = drawing([[85.3, 27.7], [85.31, 27.7], [85.31, 27.71]]);
  const ring = (three.fill.features[0]!.geometry as GeoJSON.Polygon).coordinates[0]!;
  expect(ring).toHaveLength(4);
  expect(ring[0]).toEqual(ring[3]);
});
