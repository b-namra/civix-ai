"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { acceptProposal, getTripStatus, keepRoute, tripEventsUrl } from "@/lib/api/road-updates";
import type { TripStatus } from "@/types/road-updates";

/** How often to poll when the browser or a proxy can't keep the event stream open. */
export const POLL_MS = 15_000;

type View = { tripId?: string; status?: TripStatus; polling: boolean; error?: string };

/**
 * Follow an open trip: the server pushes a `status` event whenever a road update changes
 * the part of the trip still ahead. If the event stream fails, fall back to polling.
 */
export function useLiveTrip(tripId: string | undefined) {
  const [view, setView] = useState<View>({ polling: false });
  const revision = useRef(-1);

  // Keep only news for this trip, and never go back to an older revision.
  const take = useCallback((id: string, next: TripStatus) => {
    if (next.revision < revision.current) return;
    revision.current = next.revision;
    setView((v) => ({ ...(v.tripId === id ? v : { polling: false }), tripId: id, status: next, error: undefined }));
  }, []);
  const fail = useCallback((id: string, error: string) => {
    setView((v) => ({ ...(v.tripId === id ? v : { polling: false }), tripId: id, error }));
  }, []);

  useEffect(() => {
    revision.current = -1;
    if (!tripId) return;
    let poller: ReturnType<typeof setInterval> | undefined;
    let stream: EventSource | undefined;
    let closed = false;
    const poll = async () => {
      try { take(tripId, await getTripStatus(tripId)); }
      catch (exc) { fail(tripId, exc instanceof Error ? exc.message : "Couldn't check the trip."); }
    };
    const startPolling = () => {
      if (closed || poller) return;
      stream?.close();
      setView((v) => ({ ...(v.tripId === tripId ? v : {}), tripId, polling: true }));
      void poll();
      poller = setInterval(poll, POLL_MS);
    };
    let fallback: ReturnType<typeof setTimeout> | undefined;
    if (typeof EventSource === "undefined") fallback = setTimeout(startPolling, 0);
    else {
      stream = new EventSource(tripEventsUrl(tripId));
      stream.addEventListener("status", (event) => take(tripId, JSON.parse((event as MessageEvent<string>).data) as TripStatus));
      // EventSource retries by itself; give up on it only if it is closed for good.
      stream.onerror = () => { if (stream?.readyState === EventSource.CLOSED) startPolling(); };
    }
    return () => { closed = true; stream?.close(); if (poller) clearInterval(poller); if (fallback) clearTimeout(fallback); };
  }, [tripId, take, fail]);

  const accept = useCallback(async (proposalId: string): Promise<TripStatus | undefined> => {
    if (!tripId) return undefined;
    const next = await acceptProposal(tripId, proposalId);
    take(tripId, next);
    return next;
  }, [tripId, take]);
  const keep = useCallback(async (proposalId: string) => {
    if (!tripId) return;
    take(tripId, await keepRoute(tripId, proposalId));
  }, [tripId, take]);

  const current: View = view.tripId === tripId ? view : { polling: false };
  const channel: "stream" | "polling" | "off" = !tripId ? "off" : current.polling ? "polling" : "stream";
  return { status: tripId ? current.status : undefined, channel, error: current.error, accept, keep };
}
