import { apiRequest } from "../api/http";
import type { Overview, OverviewWindow } from "./model";

/** `GET /overview`. The first answer after the server starts can be slow, so the limit is generous. */
export function getOverview(window: OverviewWindow = "7d", signal?: AbortSignal): Promise<Overview> {
  return apiRequest(`/overview?window=${window}`, { auth: false, timeoutMs: 90_000, signal });
}
