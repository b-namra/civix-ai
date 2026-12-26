import { apiRequest } from "./http";
import { officialToken } from "./road-updates";

function staff<T>(path: string, init?: RequestInit): Promise<T> {
  const token = officialToken.get();
  return apiRequest<T>(path, { ...init, headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init?.headers } });
}
const json = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });
const qs = (params: Record<string, string | number | boolean | undefined | string[]>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) { if (v === undefined || v === "") continue; (Array.isArray(v) ? v : [v]).forEach((x) => q.append(k, String(x))); }
  const s = q.toString();
  return s ? `?${s}` : "";
};

// ---------------------------------------------------------------- area alerts
export type AlertStatus = "DRAFT" | "SCHEDULED" | "SENT" | "ENDED" | "CANCELLED";
export type CapCategory = "Safety" | "Met" | "Transport" | "Health" | "Env" | "Infra" | "Other";
export type CapSeverity = "Minor" | "Moderate" | "Severe" | "Extreme";
export type CapUrgency = "Immediate" | "Expected" | "Future";
export type AlertArea =
  | { kind: "RADIUS"; lat: number; lon: number; radius_m: number; name?: string }
  | { kind: "WARD"; ward: string }
  | { kind: "POLYGON"; coordinates: Array<[number, number]> };
export interface AlertText { en: { headline: string; body: string }; ne: { headline: string; body: string } }
export interface AreaAlertInput { area: AlertArea; text: AlertText; category: CapCategory; severity: CapSeverity; urgency: CapUrgency; expires_at: string; send_at?: string | null; incident_id?: string | null }
export interface AreaAlert {
  id: string; status: AlertStatus; live: boolean; version: number; incident_id: string | null;
  area: { kind: string; name: string | null; ward_id: string | null; lat: number | null; lon: number | null; radius_m: number | null; geometry: unknown };
  text: AlertText; category: CapCategory; severity: CapSeverity; urgency: CapUrgency;
  send_at: string | null; sent_at: string | null; expires_at: string | null; ended_at: string | null; end_reason: string | null;
  delivery: { at: string; version: number; people: number; filed: number; official_alerts_off: number } | null;
  created_at: string; updated_at: string;
}
export interface AlertPreview { cap_xml: string; identifier: string; reach: { people: number; people_with_push: number; official_alerts_off: number; will_receive: number } }

export const listAreaAlerts = (status?: AlertStatus[]) => staff<AreaAlert[]>(`/official/area-alerts${qs({ status, limit: 100 })}`);
export const createAreaAlert = (input: AreaAlertInput) => staff<AreaAlert>("/official/area-alerts", json("POST", input));
export const previewAreaAlertBody = (input: AreaAlertInput) => staff<AlertPreview>("/official/area-alerts/preview", json("POST", input));
export const previewAreaAlert = (id: string) => staff<AlertPreview>(`/official/area-alerts/${id}/preview`);
export const editAreaAlert = (id: string, changes: Partial<AreaAlertInput> & { notify_again?: boolean }) => staff<AreaAlert>(`/official/area-alerts/${id}`, json("PATCH", changes));
export const sendAreaAlert = (id: string, sendAt?: string) => staff<AreaAlert>(`/official/area-alerts/${id}/send`, json("POST", sendAt ? { send_at: sendAt } : {}));
export const endAreaAlert = (id: string, reason: string) => staff<AreaAlert>(`/official/area-alerts/${id}/end`, json("POST", { reason }));
export const draftAlertFromIncident = (incidentId: string, radius_m = 500, hours = 24) => staff<AreaAlert>(`/incidents/${encodeURIComponent(incidentId)}/area-alert`, json("POST", { radius_m, hours }));
export interface ClosureDraft { incident_id: string; road_update: { kind: string; cause: string; segments: Array<{ stretch_id: string; direction: string }>; starts_at: string; expected_end_at: string; note: string; slowdown_factor: number | null; allowed_vehicles?: string[] }; distance_m: number; note: string }
export const closureDraft = (incidentId: string) => staff<ClosureDraft>(`/incidents/${encodeURIComponent(incidentId)}/closure-draft`, json("POST"));

// ---------------------------------------------------------------- reject
export const REJECT_CODES = ["DUPLICATE", "NOT_A_PROBLEM", "ALREADY_FIXED", "OUTSIDE_AREA", "NOT_OUR_RESPONSIBILITY", "INSUFFICIENT_INFORMATION", "ABUSIVE_OR_SPAM", "OTHER"] as const;
export type RejectCode = (typeof REJECT_CODES)[number];
export const rejectIncident = (incidentId: string, reason_code: RejectCode, reason: string) =>
  staff<{ incident_id: string; status: string; reporters_notified: number }>(`/incidents/${encodeURIComponent(incidentId)}/reject`, json("POST", { reason_code, reason }));

// ---------------------------------------------------------------- road clearance and evidence
export interface Verdict { status: string; confidence: number; reasons: Array<{ code?: string; text?: string }> }
export interface Clearance { id: string; road_stretch_id: string; reason: string; checked_at: string; expires_at: string; ended_at: string | null; end_reason: string | null; active: boolean; created_at: string }
export const createClearance = (body: { stretch_ids: string[]; reason: string; hours?: number; expires_at?: string }) =>
  staff<{ clearances: Array<{ clearance: Clearance; before: Verdict; after: Verdict }> }>("/official/road-clearances", json("POST", body));
export const listClearances = (activeOnly = true) => staff<Clearance[]>(`/official/road-clearances${qs({ active_only: activeOnly, limit: 100 })}`);
export const endClearance = (id: string, reason?: string) => staff<{ clearance: Clearance; after: Verdict }>(`/official/road-clearances/${id}/end`, json("POST", { reason }));
export interface EvidenceItem { id: string; kind: "CITIZEN_REPORT" | "PHOTO_MODEL"; condition: string; observed_at: string; age_minutes: number; signed_in: boolean; account_age_days: number | null; photo_confidence: number | null; has_photo: boolean; counted: boolean; weight: number; reason_code: string | null; not_counted_because: string | null }
export interface RoadEvidence { road_stretch_id: string; computed_at: string; verdict: Verdict; official_updates: Array<{ update_id: string; kind: string; cause: string; blocked: boolean }>; clearance: Clearance | null; items: EvidenceItem[]; window_hours: number }
export const roadEvidence = (stretchId: string) => staff<RoadEvidence>(`/official/roads/${encodeURIComponent(stretchId)}/evidence`);

// ---------------------------------------------------------------- admin
export interface AdminStaff { id: string; username: string; display_name: string | null; role: string; municipality: { code: string; name: string } | null; active: boolean; wards: Array<{ code: string; name: string; name_ne?: string }>; locked_until: string | null; last_sign_in_at: string | null; created_at: string }
export const STAFF_ROLES = ["MUNICIPAL_VIEWER", "MUNICIPAL_REVIEWER", "MUNICIPAL_OPERATOR", "MUNICIPAL_SUPERVISOR", "SYSTEM_ADMIN"] as const;
export const listStaff = () => staff<AdminStaff[]>("/admin/staff?limit=200");
export const createStaff = (body: { username: string; role: string; municipality_code?: string; display_name?: string; ward_codes?: string[] }) => staff<AdminStaff & { temporary_password: string }>("/admin/staff", json("POST", body));
export const updateStaff = (id: string, body: { role?: string; municipality_code?: string; display_name?: string; active?: boolean; ward_codes?: string[]; reason?: string }) => staff<AdminStaff>(`/admin/staff/${id}`, json("PATCH", body));
export const resetStaffPassword = (id: string) => staff<{ id: string; username: string; temporary_password: string }>(`/admin/staff/${id}/reset-password`, json("POST"));
export interface AdminMunicipality { id: string; code: string; name: string; name_ne?: string; boundary_loaded: boolean; wards: number }
export const listAdminMunicipalities = () => staff<AdminMunicipality[]>("/admin/municipalities");
export interface AdminWard { id: string; code: string; name: string; name_ne?: string; area_km2: number | null }
export const listAdminWards = (code: string) => staff<AdminWard[]>(`/admin/municipalities/${encodeURIComponent(code)}/wards`);
export interface OfficeConfig { offices: Array<{ key: string; name_en: string; name_ne: string }>; categories: Record<string, string>; road_classes: Record<string, string>; overrides?: unknown }
export const getOffices = (code: string) => staff<OfficeConfig>(`/admin/municipalities/${encodeURIComponent(code)}/offices`);
export const putOffices = (code: string, body: { offices: Record<string, { name_en: string; name_ne: string }>; categories: Record<string, string>; road_classes: Record<string, string>; reason?: string }) => staff<OfficeConfig>(`/admin/municipalities/${encodeURIComponent(code)}/offices`, json("PUT", body));
export interface RuleValue { value: number; default: number; unit: string; min: number; max: number; changed: boolean; description: string }
export interface Rules { version: number; editable: Record<string, RuleValue>; fixed: Record<string, unknown>; note?: string }
export const getRules = () => staff<Rules>("/admin/rules");
export const putRules = (values: Record<string, number>, reason: string) => staff<Rules>("/admin/rules", json("PUT", { values, reason }));
export interface AuditEntry { at: string; source: string; actor_user_id: string | null; actor_username: string | null; action: string; resource_type: string | null; resource_id: string | null; previous: unknown; new: unknown; reason: string | null }
export const listAudit = (params: { action?: string; actor?: string; resource_type?: string; limit?: number; offset?: number }) =>
  staff<{ from: string; to: string; count: number; entries: AuditEntry[] }>(`/admin/audit${qs({ ...params, limit: params.limit ?? 100 })}`);
export const auditCsvUrl = () => "/admin/audit?format=csv";

/** The staff dashboard counts, from the municipality's own service targets (GET /staff/dashboard). */
export interface StaffDashboard { open_total: number; overdue: number; due_soon: number; due_today: number; needs_review: number; sla_note?: string }
export const getStaffDashboard = () => staff<StaffDashboard>("/staff/dashboard");
