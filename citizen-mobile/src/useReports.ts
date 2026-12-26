/** Ties the offline queue, the API and the signed-in account together for the screens. */
import AsyncStorage from "@react-native-async-storage/async-storage";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AppState } from "react-native";
import { forgetPhoto } from "./report/capture";
import { ReportQueue, type QueuedReport, type StoredReport } from "./report/queue";
import type { MyReport } from "./report/status";
import type { Answer, ReportTransport } from "./report/transport";

export type SendResult =
  | { state: "sent"; demo: boolean }
  | { state: "queued"; reason: "offline" | "sign_in" | "rejected"; detail?: string };

export function useReports(transport: ReportTransport, signedIn: boolean) {
  const [queued, setQueued] = useState<QueuedReport[]>([]);
  const [mine, setMine] = useState<MyReport[]>([]);
  const [fetchError, setFetchError] = useState<"offline" | "sign_in" | null>(null);
  const [loading, setLoading] = useState(false);

  const queue = useMemo(
    () =>
      new ReportQueue(
        AsyncStorage,
        (report, uploaded) => transport.send(report, uploaded),
        Date.now,
        setQueued,
      ),
    [transport],
  );

  // Without a session the server has nothing to show; say so instead of asking it.
  const canFetch = signedIn || transport.demo;

  const refresh = useCallback(async () => {
    if (!canFetch) return;
    try {
      const rows = await transport.fetchMine();
      setMine(rows);
      setFetchError(null);
    } catch (error) {
      const status = (error as { status?: number }).status;
      setFetchError(status === 401 || status === 403 ? "sign_in" : "offline");
    }
  }, [transport, canFetch]);

  /** Pull-to-refresh: the same, with a spinner. */
  const pull = useCallback(async () => {
    setLoading(true);
    try {
      await refresh();
    } finally {
      setLoading(false);
    }
  }, [refresh]);

  const flush = useCallback(async () => {
    const sent = await queue.flush();
    for (const report of sent) forgetPhoto(report.photo?.uri);
    if (sent.length > 0) await refresh();
  }, [queue, refresh]);

  useEffect(() => {
    void queue.load().then(flush);
  }, [queue, flush]);

  useEffect(() => {
    const first = setTimeout(() => void refresh(), 0);
    const timer = setInterval(() => void flush(), 20_000);
    const subscription = AppState.addEventListener("change", (state) => {
      if (state === "active") {
        void flush();
        void refresh();
      }
    });
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      subscription.remove();
    };
  }, [flush, refresh]);

  // Signing in releases reports that were waiting for it.
  useEffect(() => {
    if (signedIn) void queue.releaseSignInWaiting().then(flush);
  }, [signedIn, queue, flush]);

  /** Save the report on the phone, then try to send it. Says truthfully what happened. */
  const submit = useCallback(
    async (report: StoredReport): Promise<SendResult> => {
      await queue.add(report);
      const sent = await queue.flush();
      if (sent.some((item) => item.clientId === report.clientId)) {
        forgetPhoto(report.photo?.uri);
        void refresh();
        return { state: "sent", demo: transport.demo };
      }
      const left = queue.list().find((item) => item.clientId === report.clientId);
      return {
        state: "queued",
        reason:
          left?.state === "needs_sign_in" ? "sign_in" : left?.state === "rejected" ? "rejected" : "offline",
        detail: left?.lastError,
      };
    },
    [queue, refresh, transport.demo],
  );

  const answer = useCallback(
    async (incidentId: string, value: Answer) => {
      await transport.answer(incidentId, value);
      await refresh();
    },
    [transport, refresh],
  );

  return {
    queued,
    mine: canFetch ? mine : [],
    mineError: canFetch ? fetchError : ("sign_in" as const),
    loading,
    submit,
    refresh: pull,
    answer,
    retryNow: async (clientId: string) => {
      await queue.retryNow(clientId);
      await flush();
    },
    discard: async (clientId: string) => {
      const item = queue.list().find((entry) => entry.clientId === clientId);
      forgetPhoto(item?.photo?.uri);
      await queue.discard(clientId);
    },
  };
}
