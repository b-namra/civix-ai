/** Loads the city overview and refreshes it every 30 seconds while the screen is open. */
import { useCallback, useEffect, useRef, useState } from "react";
import { getOverview } from "./api";
import type { Overview } from "./model";

export function useOverview(everyMs = 30_000) {
  const [overview, setOverview] = useState<Overview>();
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const live = useRef(true);

  const load = useCallback(async () => {
    try {
      setOverview(await getOverview("7d"));
      setFailed(false);
    } catch {
      if (live.current) setFailed(true);
    } finally {
      if (live.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    live.current = true;
    const first = setTimeout(() => void load(), 0);
    const timer = setInterval(() => void load(), everyMs);
    return () => {
      live.current = false;
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [load, everyMs]);

  return { overview, failed, loading, reload: load };
}
