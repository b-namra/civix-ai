import { useEffect, useState } from "react";
import { boxIsStreetLevel, boxKey, type Box, type PublicPin } from "./incidents";
import { getPublicPins } from "./incidentsApi";

/** Single problems for the box in view; nothing until the map is zoomed in to street level. */
export function usePins(box: Box | null) {
  const [loaded, setLoaded] = useState<{ key: string; pins: PublicPin[] }>();
  const street = box !== null && boxIsStreetLevel(box);
  const key = street ? boxKey(box) : null;
  useEffect(() => {
    if (!street || !box || !key) return;
    const stop = new AbortController();
    const load = () =>
      getPublicPins(box, "7d", stop.signal)
        .then((answer) => setLoaded({ key, pins: answer.too_large ? [] : answer.incidents }))
        .catch(() => undefined);
    void load();
    const timer = setInterval(load, 60_000);
    return () => {
      stop.abort();
      clearInterval(timer);
    };
    // `box` changes with `key`; the key is what decides a new request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return street && loaded ? loaded.pins : [];
}
