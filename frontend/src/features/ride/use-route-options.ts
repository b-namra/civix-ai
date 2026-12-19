"use client";

import { useQueries } from "@tanstack/react-query";
import { planLiveRoute } from "@/lib/api/routing";
import type { Coordinate, LiveRoute, Vehicle } from "@/types/routing";

export const VEHICLES: Vehicle[] = ["MOTORCYCLE", "CAR", "FOOT"];

const key = (c?: Coordinate) => (c ? `${c.lat.toFixed(5)},${c.lon.toFixed(5)}` : "");

/**
 * The fastest plan for each way of travelling, and the safer plan for the one
 * chosen. The plans come from the same routing the old page used.
 */
export function useRouteOptions(origin: Coordinate | undefined, destination: Coordinate | undefined, vehicle: Vehicle, departAt: string | undefined, enabled: boolean) {
  const on = enabled && !!origin && !!destination;
  const results = useQueries({
    queries: [
      ...VEHICLES.map((v) => ({
        queryKey: ["ride-plan", key(origin), key(destination), v, "FASTEST", departAt ?? "now"],
        queryFn: () => planLiveRoute(origin!, destination!, v, departAt, "FASTEST"),
        enabled: on,
        staleTime: 30_000,
        retry: false,
      })),
      {
        queryKey: ["ride-plan", key(origin), key(destination), vehicle, "SAFEST", departAt ?? "now"],
        queryFn: () => planLiveRoute(origin!, destination!, vehicle, departAt, "SAFEST"),
        enabled: on,
        staleTime: 30_000,
        retry: false,
      },
    ],
  });
  const fastest = Object.fromEntries(VEHICLES.map((v, i) => [v, results[i]])) as Record<Vehicle, (typeof results)[number]>;
  const safer = results[VEHICLES.length];
  return { fastest, safer: safer as typeof safer & { data?: LiveRoute } };
}
