import type { LoginResult, Official } from "@/types/road-updates";
import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

/** A citizen account tried to sign in to the staff dashboard. */
export class NotStaffError extends Error {
  constructor() { super("This is a citizen account."); this.name = "NotStaffError"; }
}

export const isStaffRole = (role: string | undefined | null) => !!role && role !== "CITIZEN";

/**
 * Sign in to the staff dashboard. Citizen accounts are refused: the token is not kept and the
 * session is closed again on the server.
 */
export async function staffSignIn(username: string, password: string): Promise<Official> {
  const result = await apiRequest<LoginResult>("/auth/login", { method: "POST", body: JSON.stringify({ username: username.trim(), password }) });
  if (!isStaffRole(result.official.role)) {
    try { await apiRequest("/auth/logout", { method: "POST", headers: { Authorization: `Bearer ${result.token}` } }); } catch { /* the session expires on its own */ }
    throw new NotStaffError();
  }
  officialToken.set(result.token);
  return result.official;
}

export async function staffSignOut(): Promise<void> {
  const token = officialToken.get();
  officialToken.clear();
  if (token) { try { await apiRequest("/auth/logout", { method: "POST", headers: { Authorization: `Bearer ${token}` } }); } catch { /* ignore */ } }
}
