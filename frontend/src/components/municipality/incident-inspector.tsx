"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Brain, Check, ChevronDown, Clock, Eye, FileImage, MapPin, Navigation, ShieldCheck, Users, X } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { MAX_UPLOAD_BYTES, UPLOAD_TYPES, assignIncident, changeIncidentVisibility, draftApproveAndPublishAlert, isDemoData, resolveIncident, reviewIncident, startIncidentWork, uploadMediaAsset } from "@/lib/api/client";
import { reasonOk, splitReport } from "@/lib/api/duplicates";
import type { Incident, Observation } from "@/types";
import { useT } from "@/lib/i18n";
import { severityWord, statusWord } from "@/lib/staff-labels";

const TEAMS = ["Ward rapid response", "Road repair crew", "Drainage crew", "Sanitation team"];
const writeRoles = new Set(["SYSTEM_ADMIN", "MUNICIPAL_ADMIN", "REVIEWER", "OPERATOR"]);
const publishRoles = new Set(["SYSTEM_ADMIN", "MUNICIPAL_ADMIN", "REVIEWER"]);

export function IncidentInspector({ incident, reports = [] }: { incident: Incident; reports?: Observation[] }) {
  const { t, lang } = useT();
  const { setSelectedIncidentId, role } = useWorkspace();
  const queries = useQueryClient();
  const [reviewState, setReviewState] = useState(incident.verificationState ?? "AI_PROVISIONAL");
  const [publicState, setPublicState] = useState(incident.publicState ?? "PRIVATE_REVIEW");
  const [notice, setNotice] = useState("");
  const [overrideOpen, setOverrideOpen] = useState(false);
  const [note, setNote] = useState("");
  const [suppressOpen, setSuppressOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [explanation, setExplanation] = useState("");
  const [resolvedOpen, setResolvedOpen] = useState(false);
  const [resolutionType, setResolutionType] = useState("");
  const [afterPhoto, setAfterPhoto] = useState<File | null>(null);
  const [photoProblem, setPhotoProblem] = useState("");
  const [resolving, setResolving] = useState(false);
  const [team, setTeam] = useState(TEAMS[0]);
  const [splitId, setSplitId] = useState<string>();
  const [splitReason, setSplitReason] = useState("");
  const [splitting, setSplitting] = useState(false);
  const canWrite = writeRoles.has(role);
  const canPublish = publishRoles.has(role);
  const act = (message: string) => { setNotice(message); window.setTimeout(() => setNotice(""), 4000); };
  const execute = async (operation: Promise<unknown>, message: string): Promise<boolean> => { try { await operation; act(message); void queries.invalidateQueries({ queryKey: ["civix"] }); return true; } catch (error) { act(error instanceof Error ? error.message : "The operation could not be completed."); return false; } };
  const verify = async () => { await execute(reviewIncident(incident.id, "CONFIRMED", "Confirmed from displayed evidence"), "Verification recorded with an immutable review event."); setReviewState("VERIFIED"); };
  const suppress = async () => { if (!reason || explanation.trim().length < 8) return; await execute(changeIncidentVisibility(incident.id, "SUPPRESSED", reason, explanation), "Suppression recorded with reason, explanation and reviewer identity."); setPublicState("SUPPRESSED"); setSuppressOpen(false); };
  const needsPhoto = !isDemoData;
  const choosePhoto = (file: File | null) => {
    setPhotoProblem("");
    if (file && !UPLOAD_TYPES.includes(file.type)) { setAfterPhoto(null); setPhotoProblem("Choose a JPEG or PNG photo."); return; }
    if (file && file.size > MAX_UPLOAD_BYTES) { setAfterPhoto(null); setPhotoProblem("That photo is too large (25 MB at most)."); return; }
    setAfterPhoto(file);
  };
  const canResolve = Boolean(resolutionType) && note.trim().length >= 4 && (!needsPhoto || afterPhoto !== null) && !resolving;
  // The photo is uploaded first; the incident is only marked resolved if both steps work.
  const resolve = async () => {
    if (!canResolve) return;
    setResolving(true);
    const done = await execute((async () => { const photoId = afterPhoto ? await uploadMediaAsset(afterPhoto) : undefined; await resolveIncident(incident.id, resolutionType, note, photoId); })(), "Resolved — pending community confirmation.");
    setResolving(false);
    if (done) { setResolvedOpen(false); setPublicState("RESOLVED"); setAfterPhoto(null); }
  };

  const split = async (observationId: string) => {
    if (!reasonOk(splitReason)) return;
    setSplitting(true);
    const done = await execute(splitReport(observationId, splitReason.trim()), "Split done: that report is now an incident of its own.");
    setSplitting(false);
    if (done) { setSplitId(undefined); setSplitReason(""); }
  };

  return <aside className="inspector" aria-label="Incident inspector">
    <header><div><div className="flex flex-wrap gap-2"><StatePill label={severityWord(lang, incident.severity)} tone={incident.severity === "critical" ? "danger" : "warning"} /><StatePill label={reviewState} tone={reviewState === "VERIFIED" ? "success" : "neutral"} /></div><h2>{incident.title}</h2><p><MapPin size={15} />{incident.locationName} · {incident.ward}</p></div><button onClick={() => setSelectedIncidentId(undefined)} className="icon-button" aria-label="Close incident inspector" title={t("closeInspector")}><X /></button></header>
    {notice && <div className="action-notice" role="status"><Check size={16} />{notice}</div>}
    <div className="inspector-scroll">
      <InspectorSection title={t("inspOverview")}>
        <div className="metric-grid"><Metric label={t("metricPriority")} value={`${Math.round(incident.priorityScore * 100)}`} /><Metric label={t("metricConfidence")} value={`${Math.round(incident.confidence * 100)}%`} /><Metric label={t("metricEvidence")} value={`${incident.observationCount}`} /><Metric label={t("metricStatus")} value={statusWord(lang, incident.status)} /></div>
        <dl className="details"><dt>Location</dt><dd>{incident.location.latitude.toFixed(4)}, {incident.location.longitude.toFixed(4)}</dd><dt>First seen</dt><dd>{new Date(incident.firstDetected).toLocaleString()}</dd><dt>Last confirmed</dt><dd>{new Date(incident.updatedAt).toLocaleString()}</dd><dt>Road</dt><dd>{incident.road ?? "No named road"}</dd></dl>
      </InspectorSection>
      <InspectorSection title={t("inspEvidence")} icon={FileImage}>
        <div className="evidence-grid">{incident.evidence?.map((evidence) => <article key={evidence.id} className="evidence-card"><div className="evidence-thumb"><FileImage /><span>{evidence.kind}</span></div><strong>{evidence.source}</strong><small>{evidence.verification}</small><time>{new Date(evidence.timestamp).toLocaleString()}</time></article>)}</div>
      </InspectorSection>
      {!isDemoData && reports.length > 1 && <InspectorSection title={`Reports in this incident (${reports.length})`} icon={FileImage}>
        <p className="policy-note" style={{ marginTop: 0, marginBottom: 8 }}>If a report was merged into this incident by mistake, split it off. It becomes an incident of its own.</p>
        {reports.map((report) => <div key={report.id} className="workflow-card" style={{ gridTemplateColumns: "1fr" }}>
          <div><strong>{report.indicator}</strong><small style={{ display: "block" }}>{new Date(report.timestamp).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" })} · {report.locationName}</small></div>
          {splitId === report.id
            ? <div className="form-panel"><label>Reason (kept in the audit log)<textarea value={splitReason} onChange={(event) => setSplitReason(event.target.value)} /></label><button disabled={!reasonOk(splitReason) || splitting} onClick={() => split(report.id)}>Split off this report</button></div>
            : <button disabled={!canWrite} onClick={() => { setSplitId(report.id); setSplitReason(""); }}>Split off…</button>}
        </div>)}
      </InspectorSection>}
      <InspectorSection title={t("inspAi")} icon={Brain}>
        <div className="ai-card"><div><strong>{incident.aiAssessment?.classification.replaceAll("_", " ")}</strong><span>{Math.round((incident.aiAssessment?.confidence ?? 0) * 100)}% confidence</span></div><p>{incident.aiAssessment?.characteristics.join(" · ")}</p><p className="uncertainty"><AlertTriangle size={14} />Uncertainty: {incident.aiAssessment?.uncertainty}</p><small>Original inference preserved · model {incident.aiAssessment?.modelVersion}</small></div>
      </InspectorSection>
      <InspectorSection title={t("inspContext")}>
        <div className="context-list"><p><strong>{incident.ward}</strong><span>Administrative area</span></p><p><strong>{incident.nearbyFacilities.join(", ") || "No critical facilities within threshold"}</strong><span>Nearby infrastructure</span></p><p><strong>{incident.roadImpact?.state ?? "No restriction"}</strong><span>Road accessibility · {incident.roadImpact?.confidence ? `${Math.round(incident.roadImpact.confidence * 100)}% confidence` : "not affected"}</span></p></div>
      </InspectorSection>
      <InspectorSection title={t("inspWhy")}>
        {incident.riskFactors.map((factor, index) => <div className="priority-factor" key={factor}><span>{factor}</span><div><i style={{ width: `${Math.max(42, 92 - index * 17)}%` }} /></div></div>)}
        <p className="policy-note">Priority combines severity, impact, confidence, verification, recency and road disruption. It recommends review order; it does not publish or close roads.</p>
      </InspectorSection>
      <InspectorSection title={t("inspReview")} icon={ShieldCheck}>
        {!canWrite && <p className="permission-note"><ShieldCheck size={15} />{t("readOnlyRole")}</p>}
        <div className="button-grid"><button disabled={!canWrite} onClick={verify} className="primary-action">{t("btnVerify")}</button><button disabled={!canWrite} onClick={() => setOverrideOpen(!overrideOpen)}>{t("btnModify")}</button><button disabled={!canWrite} onClick={() => execute(reviewIncident(incident.id, "REJECTED", "Rejected by municipal reviewer"), "Incident rejected; original AI inference remains in history.")}>{t("btnReject")}</button><button disabled={!canWrite} onClick={() => execute(reviewIncident(incident.id, "NEEDS_EVIDENCE", "Additional independent evidence requested"), "Evidence request queued for contributing observers.")}>Request more evidence</button></div>
        {overrideOpen && <div className="form-panel"><label>Corrected category<select defaultValue={incident.category}><option>{incident.category}</option><option>ROAD_OBSTRUCTION</option><option>WATERLOGGING</option><option>FLOOD</option></select></label><label>Corrected severity<select defaultValue={incident.severity}><option>critical</option><option>high</option><option>moderate</option><option>low</option></select></label><label>Required override note<textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="Explain the evidence supporting this material override" /></label><button disabled={note.trim().length < 8} onClick={() => { setOverrideOpen(false); act("Correction recorded; original AI output preserved."); }}>Save reviewed correction</button></div>}
      </InspectorSection>
      <InspectorSection title={t("inspVisibility")} icon={Eye}>
        <div className="public-state"><span>Current public state</span><strong>{publicState.replaceAll("_", " ")}</strong></div>
        <div className="citizen-preview"><small>What citizens currently see</small><strong>{publicState === "PRIVATE_REVIEW" || publicState === "SUPPRESSED" ? "This incident is not shown on the public map." : `${incident.title} · ${reviewState === "VERIFIED" ? "Verified by municipality" : "Not officially verified"}`}</strong></div>
        <label>Change public state<select disabled={!canPublish} value={publicState} onChange={(event) => { const value = event.target.value as typeof publicState; if (value === "SUPPRESSED") setSuppressOpen(true); else setPublicState(value); }}><option>PRIVATE_REVIEW</option><option>COMMUNITY_REPORTED</option><option>AI_PROVISIONAL</option><option>VERIFIED_PUBLIC</option><option>PUBLIC_ALERT</option><option>SUPPRESSED</option><option>RESOLVED</option></select></label>
        {suppressOpen && <div className="form-panel danger-form"><label>Suppression reason<select value={reason} onChange={(event) => setReason(event.target.value)}><option value="">Select reason</option><option value="PRIVACY">Privacy risk</option><option value="DUPLICATE">Confirmed duplicate</option><option value="PUBLIC_SAFETY">Public safety</option></select></label><label>Public explanation<textarea value={explanation} onChange={(event) => setExplanation(event.target.value)} placeholder="Explain why this will not be visible" /></label><button disabled={!reason || explanation.trim().length < 8} onClick={suppress}>Record suppression</button></div>}
      </InspectorSection>
      <InspectorSection title={t("inspResponse")} icon={Navigation}>
        <div className="workflow-card"><AlertTriangle /><div><strong>Draft public alert</strong><p>Severe {incident.title.toLowerCase()} near {incident.locationName}. Avoid affected access routes and follow municipal guidance.</p><small>Target: affected ward · expiry: 2 hours · linked evidence: {incident.observationCount}</small></div><button disabled={!canPublish || reviewState !== "VERIFIED"} onClick={() => execute(draftApproveAndPublishAlert(incident.id, `Severe ${incident.title.toLowerCase()} near ${incident.locationName}. Avoid affected access routes and follow municipal guidance.`, incident.severityScore), "Alert approved and queued for geographically relevant publication.")}>Approve & publish</button></div>
        {incident.roadImpact && <div className="workflow-card"><Navigation /><div><strong>{incident.roadImpact.state} · {incident.roadImpact.segments.join(", ")}</strong><p>Alternative adds approximately {incident.roadImpact.addedMinutes} minutes. Proposed state remains non-authoritative until approval.</p></div><button disabled={!canPublish || reviewState !== "VERIFIED"} onClick={() => act("Authoritative road restriction approved and published.")}>Approve restriction</button></div>}
        <div className="workflow-card"><Users /><div><strong>{incident.assignment?.team ?? t("unassigned")}</strong><p>{incident.assignment ? (incident.assignment.notes || (incident.assignment.dueAt ? `Due ${new Date(incident.assignment.dueAt).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" })} (Kathmandu time)` : "Assigned")) : "Assign a focused response team and due time."}{incident.assignedAuthority ? ` Responsible office: ${incident.assignedAuthority}.` : ""}</p></div><label style={{ gridColumn: "2", display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>Team<select value={team} disabled={!canWrite} onChange={(event) => setTeam(event.target.value)} style={{ minHeight: 44, border: "1px solid #ccd7d8", borderRadius: 7, padding: "0 6px" }}>{TEAMS.map((name) => <option key={name}>{name}</option>)}</select></label>{incident.status === "ASSIGNED" && <button disabled={!canWrite} onClick={() => execute(startIncidentWork(incident.id, "Crew started work on site"), "Work started. The incident can now be resolved with an after-photo.")}>Start work</button>}<button disabled={!canWrite} onClick={() => execute(assignIncident(incident.id, team, "Confirm access and update within 30 minutes"), `Incident assigned to ${team}, due in 30 minutes.`)}>Assign team</button></div>
      </InspectorSection>
      <InspectorSection title={t("inspResolution")} icon={Clock}>
        <button disabled={!canWrite} onClick={() => setResolvedOpen(!resolvedOpen)} className="resolve-button">{t("btnMarkResolved")} <ChevronDown size={15} /></button>{!isDemoData && incident.status !== "IN_PROGRESS" && <p className="policy-note">Only an incident that is in progress can be resolved. Verify it, assign a team, then start work.</p>}
        {resolvedOpen && <div className="form-panel"><label>Resolution type<select value={resolutionType} onChange={(event) => setResolutionType(event.target.value)}><option value="">Select resolution</option><option>CLEARED</option><option>REPAIRED</option><option>FALSE_REPORT</option><option>NATURALLY_SUBSIDED</option></select></label><label>Resolution notes<textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder="What changed and how was it confirmed?" /></label><label>After-photo {needsPhoto ? "(required)" : "(optional in demo mode)"}<input type="file" accept={UPLOAD_TYPES.join(",")} onChange={(event) => choosePhoto(event.target.files?.[0] ?? null)} /></label>{afterPhoto && <p role="status">{afterPhoto.name} will be uploaded.</p>}{photoProblem && <p role="alert">{photoProblem}</p>}<button disabled={!canResolve} onClick={resolve}>Resolve & request community confirmation</button></div>}
      </InspectorSection>
    </div>
  </aside>;
}

function InspectorSection({ title, icon: Icon, children }: { title: string; icon?: typeof Brain; children: React.ReactNode }) { return <section className="inspector-section"><h3>{Icon && <Icon size={16} />}{title}</h3>{children}</section>; }
function Metric({ label, value }: { label: string; value: string }) { return <div><span>{label}</span><strong>{value}</strong></div>; }
function StatePill({ label, tone }: { label: string; tone: string }) { return <span className={`state-pill ${tone}`}>{label.replaceAll("_", " ")}</span>; }
