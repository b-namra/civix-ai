/**
 * Reports waiting to be sent. They are saved on the phone first, so a report is
 * never lost and never claimed as sent before the server said so.
 *
 * Sending is safe to repeat: every report has a client id that the server uses
 * to recognise a retry (the same report is never created twice).
 */
import { retryDelay } from "../domain";
import type { PhotoCapture } from "./photoCapture";

export interface StoredReport {
  clientId: string;
  category: string;
  description: string;
  latitude: number;
  longitude: number;
  accuracyM: number | null;
  /** When the photo was taken / the report was made, not when it was finally sent. */
  observedAt: string;
  /** A photo whose hidden metadata has already been removed. */
  photo?: { uri: string; mimeType: string };
  /** How, when and where the photo was taken, kept with the report so a report sent later keeps them. */
  photoCapture?: PhotoCapture;
  /** Set once the photo upload succeeded, so a retry does not upload it again. */
  mediaAssetId?: string;
}

export type QueueState = "waiting" | "sending" | "needs_sign_in" | "rejected";

export interface QueuedReport extends StoredReport {
  state: QueueState;
  attempts: number;
  nextAttemptAt: number;
  lastError?: string;
}

export type SendOutcome =
  | { kind: "sent"; observationId: string; demo?: boolean }
  | { kind: "retry"; reason: string }
  | { kind: "sign_in" }
  | { kind: "rejected"; reason: string };

export interface KeyValueStore {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
}

export type Sender = (
  report: QueuedReport,
  uploaded: (mediaAssetId: string) => void,
) => Promise<SendOutcome>;

const KEY = "civix.report-queue.v1";

const SEP = "\u001f";
/** One stored string that holds both languages, so the queue can keep a message the server wrote twice. */
export const bilingual = (en: string, ne: string) => `${en}${SEP}${ne}`;
/** The part of a stored message that is in the person's language. */
export const inLocale = (text: string, locale: "en" | "ne") => {
  const [en, ne] = text.split(SEP);
  return locale === "ne" && ne ? ne : (en ?? "");
};

/** A failed HTTP call, carrying the status so we can tell "try later" from "never". */
export class HttpError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
    /** The API's machine-readable `detail.code`, when it sent one. */
    readonly code?: string,
    /** The Nepali text of the message, when the API sends one (`detail.message_ne`). */
    readonly detailNe?: string,
  ) {
    super(`Civix returned ${status}`);
    this.name = "HttpError";
  }
}

/** Turn whatever went wrong while sending into what the queue should do next. */
export function classifyFailure(error: unknown): SendOutcome {
  if (error instanceof HttpError) {
    if (error.status === 401 || error.status === 403) return { kind: "sign_in" };
    // The photo had not reached storage yet: upload it again later.
    if (error.code === "NOT_UPLOADED") return { kind: "retry", reason: error.detail || "Photo not uploaded" };
    if (error.status === 408 || error.status === 425 || error.status === 429 || error.status >= 500)
      return { kind: "retry", reason: `Server problem (${error.status})` };
    return {
      kind: "rejected",
      reason: error.detailNe ? bilingual(error.detail, error.detailNe) : error.detail || `Rejected (${error.status})`,
    };
  }
  // fetch() throws a TypeError when there is no connection.
  return { kind: "retry", reason: error instanceof Error ? error.message : "No connection" };
}

export class ReportQueue {
  private items: QueuedReport[] = [];
  private flushing: Promise<StoredReport[]> | undefined;

  constructor(
    private readonly store: KeyValueStore,
    private readonly send: Sender,
    private readonly now: () => number = Date.now,
    private readonly onChange: (items: QueuedReport[]) => void = () => undefined,
  ) {}

  async load(): Promise<QueuedReport[]> {
    const raw = await this.store.getItem(KEY);
    this.items = raw ? (JSON.parse(raw) as QueuedReport[]) : [];
    // A crash while sending leaves "sending" behind; those are simply waiting again.
    for (const item of this.items) if (item.state === "sending") item.state = "waiting";
    this.changed();
    return this.list();
  }

  list(): QueuedReport[] {
    return this.items.map((item) => ({ ...item }));
  }

  async add(report: StoredReport): Promise<void> {
    this.items.push({ ...report, state: "waiting", attempts: 0, nextAttemptAt: 0 });
    await this.save();
  }

  /** Try everything that is due. Returns the reports the server accepted. */
  flush(): Promise<StoredReport[]> {
    this.flushing ??= this.run().finally(() => (this.flushing = undefined));
    return this.flushing;
  }

  /** The citizen pressed "send now": forget the back-off for one report. */
  async retryNow(clientId: string): Promise<void> {
    const item = this.items.find((entry) => entry.clientId === clientId);
    if (!item) return;
    item.state = "waiting";
    item.nextAttemptAt = 0;
    delete item.lastError;
    await this.save();
  }

  /** The citizen signed in: everything that was waiting for that may be sent now. */
  async releaseSignInWaiting(): Promise<void> {
    for (const item of this.items) {
      if (item.state === "needs_sign_in") {
        item.state = "waiting";
        item.nextAttemptAt = 0;
      }
    }
    await this.save();
  }

  async discard(clientId: string): Promise<void> {
    this.items = this.items.filter((entry) => entry.clientId !== clientId);
    await this.save();
  }

  /** Milliseconds until the next report is due, or undefined if nothing will be retried. */
  nextDueIn(): number | undefined {
    const waiting = this.items.filter((item) => item.state !== "rejected");
    if (waiting.length === 0) return undefined;
    return Math.max(0, Math.min(...waiting.map((item) => item.nextAttemptAt)) - this.now());
  }

  private async run(): Promise<StoredReport[]> {
    const sent: StoredReport[] = [];
    for (const item of [...this.items]) {
      if (item.state === "rejected" || item.nextAttemptAt > this.now()) continue;
      item.state = "sending";
      this.changed();
      let outcome: SendOutcome;
      try {
        outcome = await this.send(item, (id) => {
          item.mediaAssetId = id;
        });
      } catch (error) {
        outcome = classifyFailure(error);
      }
      if (outcome.kind === "sent") {
        this.items = this.items.filter((entry) => entry.clientId !== item.clientId);
        sent.push(item);
      } else if (outcome.kind === "rejected") {
        item.state = "rejected";
        item.lastError = outcome.reason;
      } else {
        item.attempts += 1;
        item.state = outcome.kind === "sign_in" ? "needs_sign_in" : "waiting";
        item.lastError = outcome.kind === "retry" ? outcome.reason : undefined;
        item.nextAttemptAt = this.now() + retryDelay(item.attempts);
      }
      await this.save();
    }
    return sent;
  }

  private async save(): Promise<void> {
    await this.store.setItem(KEY, JSON.stringify(this.items));
    this.changed();
  }

  private changed(): void {
    this.onChange(this.list());
  }
}
