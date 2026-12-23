import { apiRequest } from "./http";
import type { Where } from "@/lib/where";

const cache = new Map<string, Promise<Where>>();
const queue: Array<{ key: string; lat: number; lon: number; done: (w: Where) => void; fail: (e: unknown) => void }> = [];
let timer: ReturnType<typeof setTimeout> | undefined;

/** Rounded to about 10 m, so points close together share one answer. */
export const whereKey = (lat: number, lon: number): string => `${lat.toFixed(4)},${lon.toFixed(4)}`;

async function flush() {
  const batch = queue.splice(0, 100);
  timer = queue.length ? setTimeout(flush, 0) : undefined;
  if (!batch.length) return;
  try {
    const found = await apiRequest<Where[]>("/places/describe", { method: "POST", body: JSON.stringify({ points: batch.map(({ lat, lon }) => ({ lat, lon })) }) });
    batch.forEach((item, i) => item.done(found[i]));
  } catch (error) {
    batch.forEach((item) => { cache.delete(item.key); item.fail(error); });
  }
}

/** Where a point is. Calls made within a few milliseconds go to the server as one request. */
export function describePoint(lat: number, lon: number): Promise<Where> {
  const key = whereKey(lat, lon);
  const known = cache.get(key);
  if (known) return known;
  const promise = new Promise<Where>((done, fail) => {
    queue.push({ key, lat: Number(lat.toFixed(5)), lon: Number(lon.toFixed(5)), done, fail });
    timer ??= setTimeout(flush, 15);
  });
  cache.set(key, promise);
  promise.catch(() => undefined);
  return promise;
}
