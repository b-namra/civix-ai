"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { searchPlaces } from "@/lib/api/places";
import type { Coordinate } from "@/types/routing";

/** Results update as you type, about 150 ms after the last key press. */
export function usePlaceSearch(query: string, near?: Coordinate) {
  const [debounced, setDebounced] = useState(query.trim());
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query.trim()), 150);
    return () => clearTimeout(timer);
  }, [query]);
  // Round the position so small GPS jitter doesn't start a new search.
  const nearKey = near ? `${near.lat.toFixed(3)},${near.lon.toFixed(3)}` : "";
  return useQuery({
    queryKey: ["places", debounced, nearKey],
    queryFn: ({ signal }) => searchPlaces(debounced, near, signal),
    enabled: debounced.length > 0,
    staleTime: 60_000,
    retry: false,
    placeholderData: (previous) => previous,
  });
}
