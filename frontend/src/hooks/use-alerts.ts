"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { listAlerts, listFollowedAreas, openAlertStream, whoAmI } from "@/lib/api/alerts";
import { followStream } from "@/lib/api/sse";
import { officialToken } from "@/lib/api/road-updates";
import { ApiError } from "@/lib/api/http";
import { applyAlertUpdate } from "@/lib/alerts-state";
import type { AlertList, UserAlert } from "@/types/alerts";

const KEY = ["alerts"] as const;

/**
 * The signed-in person, their alerts and followed areas, kept fresh by the live stream.
 * `signedIn` is null until the stored token has been checked with the server.
 */
export function useAlertsFeed() {
  const client = useQueryClient();
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [live, setLive] = useState<"live" | "reconnecting" | "off">("off");
  useEffect(() => { const first = setTimeout(() => setToken(officialToken.get()), 0); return () => clearTimeout(first); }, []);

  const account = useQuery({ queryKey: [...KEY, "me", token], queryFn: whoAmI, enabled: !!token, retry: false, staleTime: 60_000 });
  const expired = account.error instanceof ApiError && account.error.status === 401;
  useEffect(() => {
    if (!expired) return;
    officialToken.clear();
    const t = setTimeout(() => setToken(null), 0);
    return () => clearTimeout(t);
  }, [expired]);

  const signedIn = token === undefined ? null : !!token && !expired && !!account.data;
  const alerts = useQuery({ queryKey: [...KEY, "list", token], queryFn: listAlerts, enabled: signedIn === true, refetchInterval: 120_000 });
  const areas = useQuery({ queryKey: [...KEY, "areas", token], queryFn: listFollowedAreas, enabled: signedIn === true });

  useEffect(() => {
    if (signedIn !== true) return;
    const stream = new AbortController();
    void followStream({
      signal: stream.signal,
      open: openAlertStream,
      onState: setLive,
      onEvent: (event) => {
        if (event.event === "alert_update") {
          // The same alert, changed (ended, cancelled or run out): replace it at once, then confirm with the server.
          try {
            const updated = JSON.parse(event.data) as UserAlert;
            client.setQueriesData<AlertList>({ queryKey: [...KEY, "list"] }, (current) => applyAlertUpdate(current, updated));
          } catch { /* a malformed event: the refetch below still brings the change */ }
        }
        void client.invalidateQueries({ queryKey: [...KEY, "list"] });
        // An alert usually means something changed: a report moved on, or a road's status did.
        for (const key of ["my-reports", "public-road-updates", "overview"]) void client.invalidateQueries({ queryKey: [key] });
      },
    }).then((end) => { if (end === "signed-out") { officialToken.clear(); setToken(null); } });
    return () => { stream.abort(); setLive("off"); };
  }, [signedIn, client]);

  const refresh = () => client.invalidateQueries({ queryKey: KEY });
  const signedOut = () => { client.removeQueries({ queryKey: KEY }); setToken(officialToken.get()); };
  return { signedIn, account: account.data, alerts: alerts.data, areas: areas.data, live, error: alerts.error ?? areas.error, refresh, signedOut, signedInNow: () => setToken(officialToken.get()) };
}
