import { describe, expect, it } from "vitest";
import { followStream, parseSse, type SseEvent } from "./sse";

describe("alert stream", () => {
  it("parses events, ignores keep-alives and keeps the unfinished tail", () => {
    const parsed = parseSse("retry: 3000\n\n: keep-alive\n\nevent: alert\nid: 1\ndata: {}\n\nevent: al");
    expect(parsed.events).toEqual([{ event: "alert", data: "{}" }]);
    expect(parsed.rest).toBe("event: al");
  });

  it("reads across chunk boundaries, reconnects with back-off, and stops when the session ends", async () => {
    const chunks = (parts: string[]) => new Response(new ReadableStream({ start(c) { for (const p of parts) c.enqueue(new TextEncoder().encode(p)); c.close(); } }));
    const answers = [chunks(["event: rea", "dy\ndata: {}\n\n"]), new Response(null, { status: 503 }), new Response(null, { status: 401 })];
    const seen: SseEvent[] = [];
    const waits: number[] = [];
    const end = await followStream({ open: async () => answers.shift()!, onEvent: (e) => seen.push(e), signal: new AbortController().signal, sleep: async (ms) => void waits.push(ms) });
    expect(end).toBe("signed-out");
    expect(seen.map((e) => e.event)).toEqual(["ready"]);
    expect(waits).toEqual([3000, 6000]);
  });
});
