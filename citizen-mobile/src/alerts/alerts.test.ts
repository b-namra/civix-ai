import { describe, expect, it } from "vitest";
import { createAlertsApi } from "./api";
import { followStream, parseSse, type SseEvent } from "./stream";

describe("alerts API", () => {
  it("sends the bearer token and follows an area in the server's shape", async () => {
    const calls: [string, RequestInit][] = [];
    const api = createAlertsApi({
      apiUrl: "http://api/v1",
      getToken: async () => "t",
      fetchImpl: (async (url: string, init: RequestInit) => {
        calls.push([url, init]);
        return new Response(JSON.stringify({ unread: 0, alerts: [] }), { status: 200 });
      }) as unknown as typeof fetch,
    });
    await api.list();
    await api.follow({ name: "Here", latitude: 27.7, longitude: 85.3, radius_m: 1000 });
    expect(calls.map(([url]) => url)).toEqual(["http://api/v1/alerts", "http://api/v1/alerts/subscriptions"]);
    expect((calls[0]![1].headers as Record<string, string>).Authorization).toBe("Bearer t");
    expect(JSON.parse(calls[1]![1].body as string)).toMatchObject({ kind: "AREA", radius_m: 1000 });
  });
});

describe("alert stream", () => {
  it("parses events, ignores keep-alives and keeps the unfinished tail", () => {
    const parsed = parseSse("retry: 3000\n\n: keep-alive\n\nevent: alert\nid: 1\ndata: {}\n\nevent: al");
    expect(parsed.events).toEqual([{ event: "alert", data: "{}" }]);
    expect(parsed.rest).toBe("event: al");
  });

  it("reads across chunk boundaries, reconnects, and stops when the session ends", async () => {
    const chunks = (parts: string[]) =>
      new Response(
        new ReadableStream({
          start(controller) {
            for (const part of parts) controller.enqueue(new TextEncoder().encode(part));
            controller.close();
          },
        }),
      );
    const answers = [
      chunks(["event: rea", "dy\ndata: {}\n\n"]),
      new Response(null, { status: 503 }),
      new Response(null, { status: 401 }),
    ];
    const seen: SseEvent[] = [];
    const waits: number[] = [];
    await followStream({
      open: async () => answers.shift()!,
      onEvent: (event) => seen.push(event),
      signal: new AbortController().signal,
      sleep: async (ms) => void waits.push(ms),
    });
    expect(seen.map((e) => e.event)).toEqual(["ready"]);
    expect(waits).toEqual([3000, 6000]);
  });
});
