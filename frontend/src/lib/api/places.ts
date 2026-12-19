import { apiRequest } from "./http";
import type { Place, PlaceStatus } from "@/types/places";
import type { Coordinate } from "@/types/routing";

export function searchPlaces(q: string, near?: Coordinate, signal?: AbortSignal): Promise<Place[]> {
  const params = new URLSearchParams({ q, limit: "8" });
  if (near) { params.set("lat", near.lat.toFixed(5)); params.set("lon", near.lon.toFixed(5)); }
  return apiRequest(`/places/search?${params}`, { signal });
}

export const nearestPlace = (at: Coordinate, signal?: AbortSignal): Promise<Place | null> =>
  apiRequest(`/places/nearest?lat=${at.lat.toFixed(5)}&lon=${at.lon.toFixed(5)}`, { signal });

export const getPlaceStatus = (): Promise<PlaceStatus> => apiRequest("/places/status");
