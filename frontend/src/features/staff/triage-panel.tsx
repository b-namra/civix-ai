"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { bandWord, getIncidentTriage, points, setIncidentPriority, sourceWord, triageWord, type Triage, type TriageReason } from "@/lib/api/triage";
import type { Lang } from "@/lib/i18n";

/** "58 · Suggested by rules" for the queue row. */
export function TriageBadge({ triage, lang }: { triage: Triage | undefined; lang: Lang }) {
  if (!triage) return null;
  const p = triage.priority, s = triage.severity;
  const scored = p.value != null;
  return <span data-testid="triage-badge" data-source={p.source} className={`rounded-full px-2 py-0.5 text-xs font-semibold ${p.source === "STAFF" ? "bg-sky-100 text-sky-900" : scored ? "bg-amber-50 text-amber-900" : "bg-slate-100 text-slate-600"}`}>
    {scored ? `${triageWord("priority", lang)} ${points(p.value)}${s.band ? ` · ${triageWord("severity", lang)} ${bandWord(s.band, lang)}` : ""} · ${sourceWord(p, lang)}` : triageWord("notScored", lang)}
  </span>;
}

function Reasons({ title, list }: { title: string; list: TriageReason[] }) {
  return <div className="triage-reasons"><strong>{title}</strong><ul>{list.map((r, i) => <li key={i}><span>{r.text}</span><b>{r.points > 0 ? `+${r.points}` : "0"}</b></li>)}</ul></div>;
}

/** The incident's severity and priority, where they come from, why, what is missing, and staff's own value. */
export function TriagePanel({ incidentId, lang, canSet }: { incidentId: string; lang: Lang; canSet: boolean }) {
  const q = useQuery({ queryKey: ["triage", incidentId], queryFn: () => getIncidentTriage(incidentId), retry: false, staleTime: 15_000 });
  const client = useQueryClient();
  const [sev, setSev] = useState(""), [pri, setPri] = useState(""), [reason, setReason] = useState("");
  const [state, setState] = useState<"idle" | "busy" | "saved" | "failed">("idle");
  const t = q.data;
  if (!t) return q.isLoading ? <p className="policy-note">…</p> : null;
  const sug = t.suggestion;
  const save = async (body: Parameters<typeof setIncidentPriority>[1]) => {
    setState("busy");
    try {
      const answer = await setIncidentPriority(incidentId, body);
      client.setQueryData(["triage", incidentId], answer.triage);
      void client.invalidateQueries({ queryKey: ["triage-queue"] });
      setState("saved"); setSev(""); setPri(""); setReason("");
    } catch { setState("failed"); }
  };
  const num = (v: string) => (v.trim() === "" ? undefined : Math.min(100, Math.max(0, Number(v))) / 100);
  const value = (label: string, v: Triage["priority"], band?: string) => <div className="triage-value" data-testid={`triage-${label}`} data-source={v.source}>
    <span>{triageWord(label === "priority" ? "priority" : "severity", lang)}</span>
    <strong>{v.value == null ? triageWord("notScored", lang) : `${points(v.value)}${band ? ` · ${bandWord(band, lang)}` : ""}`}</strong>
    <small>{sourceWord(v, lang)}</small>
  </div>;
  return <div className="triage-panel" data-testid="triage-panel">
    <div className="triage-values">{value("priority", t.priority)}{value("severity", t.severity, t.severity.band)}</div>
    {(t.priority.source === "STAFF" || t.severity.source === "STAFF") && <p className="policy-note">{triageWord("staffOverrides", lang)}</p>}
    <p className="triage-label" data-testid="triage-label">{sug.status === "SCORED" ? triageWord("suggested", lang) : triageWord("notScored", lang)}{sug.why_not ? ` — ${sug.why_not}` : ""}</p>
    {sug.priority && <Reasons title={triageWord("why", lang)} list={sug.priority.reasons} />}
    {sug.severity && <Reasons title={triageWord("severityWhy", lang)} list={sug.severity.reasons} />}
    {sug.missing.length > 0 && <div className="triage-missing" data-testid="triage-missing"><strong>{triageWord("missing", lang)}</strong><ul>{sug.missing.map((m) => <li key={m}>{m}</li>)}</ul></div>}
    <p className="policy-note">{triageWord("rulesNote", lang)}</p>
    {canSet && <form className="form-panel triage-form" onSubmit={(e) => { e.preventDefault(); const body: Parameters<typeof setIncidentPriority>[1] = { reason: reason.trim() || undefined }; const p = num(pri), s = num(sev); if (p !== undefined) body.priority = p; if (s !== undefined) body.severity = s; void save(body); }}>
      <strong>{triageWord("setOwn", lang)}</strong>
      <label>{triageWord("priority", lang)} <small>({triageWord("outOf", lang)})</small><input type="number" min={0} max={100} value={pri} onChange={(e) => setPri(e.target.value)} data-testid="triage-set-priority" /></label>
      <label>{triageWord("severity", lang)} <small>({triageWord("outOf", lang)})</small><input type="number" min={0} max={100} value={sev} onChange={(e) => setSev(e.target.value)} data-testid="triage-set-severity" /></label>
      <label>{triageWord("reason", lang)}<input value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} /></label>
      <div className="triage-buttons">
        <button type="submit" disabled={state === "busy" || (pri.trim() === "" && sev.trim() === "")}>{triageWord("save", lang)}</button>
        {(t.priority.source === "STAFF" || t.severity.source === "STAFF") && <button type="button" disabled={state === "busy"} data-testid="triage-clear" onClick={() => void save({ priority: null, severity: null, reason: reason.trim() || undefined })}>{triageWord("clear", lang)}</button>}
      </div>
      {state === "saved" && <p role="status">{triageWord("saved", lang)}</p>}
      {state === "failed" && <p role="alert">{triageWord("failed", lang)}</p>}
    </form>}
  </div>;
}
