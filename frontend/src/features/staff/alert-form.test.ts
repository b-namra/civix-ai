import { expect, it } from "vitest";
import { parsePolygon } from "./alert-form";
import { keysForEvent } from "@/lib/api/staff-events";

it("reads polygon lines as longitude, latitude and rejects a bad line", () => {
  expect(parsePolygon("85.31, 27.70\n85.33 27.70\n\n85.32,27.72")).toEqual([[85.31, 27.7], [85.33, 27.7], [85.32, 27.72]]);
  expect(parsePolygon("85.31, 27.70\nnope")).toBeNull();
});

it("maps live staff events to the screens that must reload", () => {
  expect(keysForEvent("closure.created")).toContainEqual(["official-road-updates"]);
  expect(keysForEvent("incident.status")).toContainEqual(["civix"]);
  expect(keysForEvent("something.else")).toEqual([]);
});
