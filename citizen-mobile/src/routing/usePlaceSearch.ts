import { useEffect, useState } from "react";
import { searchPlaces, type LatLon, type Place } from "./api";

/** Search places 250 ms after the person stops typing. */
export function usePlaceSearch(query: string, near?: LatLon) {
  const [state, setState] = useState<{ q: string; places: Place[]; failed: boolean }>({ q: "", places: [], failed: false });
  const q = query.trim();
  useEffect(() => {
    if (q.length < 2) return;
    const stop = new AbortController();
    const timer = setTimeout(() => {
      searchPlaces(q, near, stop.signal)
        .then((places) => setState({ q, places, failed: false }))
        .catch(() => !stop.signal.aborted && setState({ q, places: [], failed: true }));
    }, 250);
    return () => {
      clearTimeout(timer);
      stop.abort();
    };
    // `near` is a new object each render; only its values matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, near?.lat, near?.lon]);
  const done = state.q === q && q.length >= 2;
  return { places: done ? state.places : [], searching: q.length >= 2 && !done, failed: done && state.failed };
}
