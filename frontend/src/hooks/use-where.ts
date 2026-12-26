import { useQuery } from "@tanstack/react-query";
import { describePoint, whereKey } from "@/lib/api/where";
import { isDemoData } from "@/lib/api/client";

/** The words for a point: road or nearest named road, municipality and ward. Undefined while loading or when the server cannot say. */
export function useWhere(lat: number | null | undefined, lon: number | null | undefined) {
  const has = lat != null && lon != null && Number.isFinite(lat) && Number.isFinite(lon);
  return useQuery({
    queryKey: ["where", has ? whereKey(lat, lon) : null],
    queryFn: () => describePoint(lat as number, lon as number),
    enabled: has && !isDemoData, retry: false, staleTime: 10 * 60_000,
  });
}
