import type { AlertList, UserAlert } from "@/types/alerts";

/** In force: every non-official alert, and an official one only while the server says so. */
export const inForce = (a: UserAlert): boolean => !a.area_alert || a.area_alert.in_force;

/**
 * Alerts in force, and the official ones that are over (ended, cancelled or expired) for history.
 * Of several copies of one official alert (sent again after an edit), only the newest is shown.
 */
export function splitAlerts(list: UserAlert[]): { active: UserAlert[]; ended: UserAlert[] } {
  const newest = new Map<string, UserAlert>();
  for (const a of list) {
    const key = a.area_alert?.id ?? a.data?.area_alert_id;
    if (!key) continue;
    const seen = newest.get(key);
    if (!seen || (a.data?.version ?? 0) > (seen.data?.version ?? 0) || ((a.data?.version ?? 0) === (seen.data?.version ?? 0) && a.created_at > seen.created_at)) newest.set(key, a);
  }
  const shown = list.filter((a) => { const key = a.area_alert?.id ?? a.data?.area_alert_id; return !key || newest.get(key) === a; });
  return { active: shown.filter(inForce), ended: shown.filter((a) => !inForce(a)) };
}

/** An "alert_update" from the live stream: the whole alert again, same id. Replace it; never count it as new. */
export function applyAlertUpdate(current: AlertList | undefined, updated: UserAlert): AlertList | undefined {
  if (!current) return current;
  const had = current.alerts.find((a) => a.id === updated.id);
  if (!had) return current;
  const alerts = current.alerts.map((a) => (a.id === updated.id ? updated : a));
  // An alert that is no longer in force no longer waits to be read.
  const unread = alerts.filter((a) => !a.read_at && inForce(a)).length;
  return { ...current, alerts, unread: Math.min(current.unread, unread) };
}
