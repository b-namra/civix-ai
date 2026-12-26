import { apiRequest } from "../api/http";
import type { Box, PublicIncident, PublicPins } from "./incidents";


export const getPublicPins = (box: Box, window: "24h" | "7d" | "30d" = "7d", signal?: AbortSignal): Promise<PublicPins> =>
  apiRequest(`/public/incidents?bbox=${box.map((n) => n.toFixed(5)).join(",")}&window=${window}`, { auth: false, signal });

export const getPublicIncident = (id: string, signal?: AbortSignal): Promise<PublicIncident> =>
  apiRequest(`/public/incidents/${encodeURIComponent(id)}`, { auth: false, signal });

/** "I saw this too": one more report of the problem. Needs a signed-in account. */
export const meToo = (id: string): Promise<{ duplicate: boolean }> =>
  apiRequest(`/incidents/${encodeURIComponent(id)}/me-too`, { method: "POST", body: JSON.stringify({}) });
