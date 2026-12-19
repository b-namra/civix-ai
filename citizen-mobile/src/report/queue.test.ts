import { describe, expect, it } from "vitest";
import {
  HttpError,
  ReportQueue,
  classifyFailure,
  type KeyValueStore,
  type SendOutcome,
  type StoredReport,
} from "./queue";

function memoryStore(): KeyValueStore & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: async (key) => data.get(key) ?? null,
    setItem: async (key, value) => void data.set(key, value),
  };
}

const report = (id: string): StoredReport => ({
  clientId: id,
  category: "POTHOLE",
  description: "deep hole",
  latitude: 27.7,
  longitude: 85.3,
  accuracyM: 8,
  observedAt: "2026-07-01T10:00:00Z",
  photo: { uri: "file:///clean.jpg", mimeType: "image/jpeg" },
});

function setup(outcomes: SendOutcome[] | ((id: string, n: number) => SendOutcome)) {
  const store = memoryStore();
  let now = 1_000_000;
  const calls: string[] = [];
  const counts: Record<string, number> = {};
  const queue = new ReportQueue(
    store,
    async (item) => {
      calls.push(item.clientId);
      counts[item.clientId] = (counts[item.clientId] ?? 0) + 1;
      return typeof outcomes === "function"
        ? outcomes(item.clientId, counts[item.clientId]!)
        : (outcomes.shift() ?? { kind: "sent", observationId: "o" });
    },
    () => now,
  );
  return { store, queue, calls, advance: (ms: number) => (now += ms) };
}

describe("offline report queue", () => {
  it("is not 'sent' until the server says so, and keeps the report if it fails", async () => {
    const { queue } = setup([{ kind: "retry", reason: "No connection" }]);
    await queue.add(report("a"));
    expect(await queue.flush()).toEqual([]);
    const [item] = queue.list();
    expect(item).toMatchObject({ state: "waiting", attempts: 1, lastError: "No connection" });
  });

  it("retries later with growing waits, and sends once the connection is back", async () => {
    const { queue, advance, calls } = setup((_, n) =>
      n < 3 ? { kind: "retry", reason: "offline" } : { kind: "sent", observationId: "o1" },
    );
    await queue.add(report("a"));
    await queue.flush(); // attempt 1 fails: wait 2 s
    await queue.flush(); // not due yet: nothing is sent
    expect(calls).toHaveLength(1);
    advance(2_100);
    await queue.flush(); // attempt 2 fails: wait 4 s
    advance(3_000);
    await queue.flush();
    expect(calls).toHaveLength(2);
    advance(1_200);
    const sent = await queue.flush();
    expect(sent.map((item) => item.clientId)).toEqual(["a"]);
    expect(queue.list()).toEqual([]);
    expect(queue.nextDueIn()).toBeUndefined();
  });

  it("survives an app restart", async () => {
    const first = setup([{ kind: "retry", reason: "offline" }]);
    await first.queue.add(report("a"));
    await first.queue.flush();
    const restarted = new ReportQueue(first.store, async () => ({ kind: "sent", observationId: "o" }));
    expect((await restarted.load()).map((item) => item.clientId)).toEqual(["a"]);
    expect((await restarted.load())[0]?.photo?.uri).toBe("file:///clean.jpg");
  });

  it("holds reports that need sign-in and releases them when the citizen signs in", async () => {
    let signedIn = false;
    const { queue, calls } = setup(() =>
      signedIn ? { kind: "sent", observationId: "o" } : { kind: "sign_in" },
    );
    await queue.add(report("a"));
    await queue.flush();
    expect(queue.list()[0]?.state).toBe("needs_sign_in");
    signedIn = true;
    await queue.flush(); // still backing off
    expect(calls).toHaveLength(1);
    await queue.releaseSignInWaiting();
    expect((await queue.flush()).map((item) => item.clientId)).toEqual(["a"]);
  });

  it("never retries a report the server refused", async () => {
    const { queue, calls } = setup([{ kind: "rejected", reason: "Unknown media asset" }]);
    await queue.add(report("a"));
    await queue.flush();
    await queue.flush();
    expect(calls).toHaveLength(1);
    expect(queue.list()[0]).toMatchObject({ state: "rejected", lastError: "Unknown media asset" });
    await queue.retryNow("a");
    expect(queue.list()[0]?.state).toBe("waiting");
  });

  it("does not send the same report twice when flushed at the same time", async () => {
    const { queue, calls } = setup([{ kind: "sent", observationId: "o" }]);
    await queue.add(report("a"));
    await Promise.all([queue.flush(), queue.flush(), queue.flush()]);
    expect(calls).toEqual(["a"]);
  });

  it("remembers an uploaded photo so a retry does not upload it again", async () => {
    const store = memoryStore();
    const uploads: string[] = [];
    const queue = new ReportQueue(store, async (item, uploaded) => {
      if (!item.mediaAssetId) {
        uploads.push(item.clientId);
        uploaded("asset-1");
      }
      return { kind: "retry", reason: "report call failed" };
    }, () => 0);
    await queue.add(report("a"));
    await queue.flush();
    await queue.retryNow("a");
    await queue.flush();
    expect(uploads).toEqual(["a"]);
    expect(queue.list()[0]?.mediaAssetId).toBe("asset-1");
  });

  it("an unexpected crash while sending becomes a retry, not a lost report", async () => {
    const queue = new ReportQueue(memoryStore(), async () => {
      throw new TypeError("Network request failed");
    });
    await queue.add(report("a"));
    await queue.flush();
    expect(queue.list()).toHaveLength(1);
  });

  it("tells temporary failures from permanent ones", () => {
    expect(classifyFailure(new HttpError(401, ""))).toEqual({ kind: "sign_in" });
    expect(classifyFailure(new HttpError(503, ""))).toMatchObject({ kind: "retry" });
    expect(classifyFailure(new HttpError(429, ""))).toMatchObject({ kind: "retry" });
    expect(classifyFailure(new HttpError(422, "Unknown media asset"))).toEqual({
      kind: "rejected",
      reason: "Unknown media asset",
    });
    expect(classifyFailure(new TypeError("fetch failed"))).toMatchObject({ kind: "retry" });
  });
});
