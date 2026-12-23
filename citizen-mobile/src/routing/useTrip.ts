/**
 * Follow an open trip: the server pushes a `status` event when a road update changes the part
 * of the trip still ahead. While the stream is down, the status is polled every 15 seconds.
 */
import { fetch as streamingFetch } from "expo/fetch";
import { useCallback, useEffect, useRef, useState } from "react";
import { followStream } from "../alerts/stream";
import { API_URL } from "../report/config";
import {
  acceptProposal,
  getTripStatus,
  keepRoute,
  postTripPosition,
  tripEventsPath,
  type LatLon,
  type TripStatus,
} from "./api";

export const POLL_MS = 15_000;
export const POSITION_MS = 10_000;

export function useTrip(tripId: string | undefined, position: () => Promise<LatLon | undefined>) {
  const [status, setStatus] = useState<TripStatus>();
  const [channel, setChannel] = useState<"stream" | "polling">("polling");
  const revision = useRef(-1);

  const take = useCallback((next: TripStatus) => {
    if (next.revision < revision.current) return; // never go back to older news
    revision.current = next.revision;
    setStatus(next);
  }, []);

  useEffect(() => {
    revision.current = -1;
    if (!tripId) return;
    const stop = new AbortController();
    let streaming = false;
    const poll = async () => {
      try {
        take(await getTripStatus(tripId));
      } catch {
        /* the next poll tries again */
      }
    };
    void poll();
    void followStream({
      signal: stop.signal,
      open: async (signal) =>
        (await streamingFetch(`${API_URL}${tripEventsPath(tripId)}`, {
          headers: { Accept: "text/event-stream" },
          signal,
        })) as unknown as Response,
      onEvent: (event) => {
        if (event.event !== "status") return;
        try {
          take(JSON.parse(event.data) as TripStatus);
        } catch {
          /* a damaged event is skipped */
        }
      },
      onState: (state) => {
        streaming = state === "live";
        setChannel(streaming ? "stream" : "polling");
      },
    });
    const poller = setInterval(() => {
      if (!streaming) void poll();
    }, POLL_MS);
    // Tell the server where the traveller is, so it judges the road still ahead from there.
    const sender = setInterval(async () => {
      const at = await position();
      if (!at) return;
      try {
        take(await postTripPosition(tripId, at));
      } catch {
        /* offline: the trip clock keeps going on the server */
      }
    }, POSITION_MS);
    return () => {
      stop.abort();
      clearInterval(poller);
      clearInterval(sender);
    };
  }, [tripId, take, position]);

  const accept = useCallback(
    async (proposalId: string) => {
      if (!tripId) return undefined;
      const next = await acceptProposal(tripId, proposalId);
      take(next);
      return next;
    },
    [tripId, take],
  );
  const keep = useCallback(
    async (proposalId: string) => {
      if (tripId) take(await keepRoute(tripId, proposalId));
    },
    [tripId, take],
  );

  return { status: tripId ? status : undefined, channel, accept, keep };
}
