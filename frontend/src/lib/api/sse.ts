/**
 * Server-Sent Events over fetch. The alert stream needs an Authorization header, which the
 * browser's EventSource cannot send. The stream is only a nudge: callers reload the list on
 * every event, including `ready`, which the server sends on each (re)connection.
 */
export interface SseEvent { event: string; data: string }

/** Split off the complete events; `rest` is the unfinished tail to put in front of the next chunk. */
export function parseSse(buffer: string): { events: SseEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SseEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (data.length > 0) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

export const FIRST_RETRY_MS = 3_000;
export const MAX_RETRY_MS = 60_000;

/** Stay connected until `signal` aborts or the server says the session is over (401/403). */
export async function followStream(options: {
  open: (signal: AbortSignal) => Promise<Response>;
  onEvent: (event: SseEvent) => void;
  onState?: (state: "live" | "reconnecting") => void;
  signal: AbortSignal;
  sleep?: (ms: number) => Promise<void>;
}): Promise<"ended" | "signed-out"> {
  const sleep = options.sleep ?? ((ms: number) => new Promise<void>((done) => setTimeout(done, ms)));
  let delay = FIRST_RETRY_MS;
  while (!options.signal.aborted) {
    try {
      const response = await options.open(options.signal);
      if (response.status === 401 || response.status === 403) return "signed-out";
      if (response.ok && response.body) {
        options.onState?.("live");
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done || options.signal.aborted) break;
          const parsed = parseSse(buffer + decoder.decode(value, { stream: true }));
          buffer = parsed.rest;
          for (const event of parsed.events) {
            delay = FIRST_RETRY_MS;
            options.onEvent(event);
          }
        }
      }
    } catch { /* offline, or aborted */ }
    if (options.signal.aborted) break;
    options.onState?.("reconnecting");
    await sleep(delay);
    delay = Math.min(delay * 2, MAX_RETRY_MS);
  }
  return "ended";
}
