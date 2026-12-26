/** Loads the signed-in person's alerts and keeps them fresh while the app is open. */
import { fetch as streamingFetch } from "expo/fetch";
import { useCallback, useEffect, useState } from "react";
import { AppState } from "react-native";
import { getAuthToken } from "../auth";
import { API_URL } from "../report/config";
import { createAlertsApi, type FollowedArea, type MyAlert } from "./api";
import { followStream } from "./stream";

const api = createAlertsApi({ apiUrl: API_URL, getToken: getAuthToken });

interface State {
  owner?: string;
  alerts: MyAlert[];
  areas: FollowedArea[];
  unread: number;
  offline: boolean;
}
const empty: State = { alerts: [], areas: [], unread: 0, offline: false };

/** `owner` is the signed-in username, or undefined when there is nothing to load. */
export function useAlerts(owner: string | undefined) {
  const [state, setState] = useState<State>(empty);

  const refresh = useCallback(async () => {
    if (!owner) return;
    try {
      const [mine, areas] = await Promise.all([api.list(), api.areas()]);
      setState({ owner, alerts: mine.alerts, unread: mine.unread, areas, offline: false });
    } catch {
      setState((old) => ({ ...(old.owner === owner ? old : empty), owner, offline: true }));
    }
  }, [owner]);

  useEffect(() => {
    if (!owner) return;
    let stream: AbortController | undefined;
    const stop = () => {
      stream?.abort();
      stream = undefined;
    };
    const start = () => {
      stop();
      stream = new AbortController();
      void refresh();
      void followStream({
        signal: stream.signal,
        onEvent: () => void refresh(),
        open: async (signal) => {
          const token = await getAuthToken();
          return (await streamingFetch(`${API_URL}/alerts/events`, {
            headers: { Accept: "text/event-stream", Authorization: `Bearer ${token}` },
            signal,
          })) as unknown as Response;
        },
      });
    };
    const first = setTimeout(start, 0);
    const subscription = AppState.addEventListener("change", (next) => {
      if (next === "active") start();
      else if (next === "background") stop();
    });
    return () => {
      clearTimeout(first);
      subscription.remove();
      stop();
    };
  }, [owner, refresh]);

  const then = async (action: Promise<unknown>) => {
    await action;
    await refresh();
  };

  // Never show one person's alerts to the next one who signs in.
  const shown = owner && state.owner === owner ? state : empty;
  return {
    ...shown,
    refresh,
    markRead: (id: string) => then(api.markRead(id)),
    markAllRead: () => then(api.markAllRead()),
    follow: (area: Parameters<typeof api.follow>[0]) => then(api.follow(area)),
    unfollow: (id: string) => then(api.unfollow(id)),
  };
}
