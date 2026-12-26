"use client";

import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { isDemoData } from "@/lib/api/client";
import { followStream } from "@/lib/api/sse";
import { keysForEvent, openStaffEvents, setStreamState } from "@/lib/api/staff-events";

/** Keeps one /staff/events connection open for the staff dashboard and refreshes screens from it. */
export function StaffEventsBridge() {
  const client = useQueryClient();
  useEffect(() => {
    if (isDemoData) return;
    const stop = new AbortController();
    let pending: ReturnType<typeof setTimeout> | undefined;
    const queued = new Map<string, string[]>();
    const flush = () => { pending = undefined; for (const key of queued.values()) void client.invalidateQueries({ queryKey: key }); queued.clear(); };
    void followStream({
      signal: stop.signal,
      open: (signal) => openStaffEvents(signal),
      onState: setStreamState,
      onEvent: (event) => {
        for (const key of keysForEvent(event.event)) queued.set(key.join("/"), key);
        if (queued.size > 0 && pending === undefined) pending = setTimeout(flush, 400);
      },
    }).then((result) => { if (result === "signed-out") setStreamState("off"); });
    return () => { stop.abort(); if (pending) clearTimeout(pending); setStreamState("off"); };
  }, [client]);
  return null;
}
