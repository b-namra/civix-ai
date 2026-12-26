"use client";


import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Brain, Check, ChevronDown, Clock, Eye, FileImage, MapPin, Navigation, ShieldCheck, Users, X } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { MAX_UPLOAD_BYTES, UPLOAD_TYPES, assignIncident, changeIncidentVisibility, draftApproveAndPublishAlert, isDemoData, resolveIncident, reviewIncident, startIncidentWork, uploadMediaAsset } from "@/lib/api/client";
import { reasonOk, splitReport } from "@/lib/api/duplicates";
import { allPhotos, getInspectorReports, setPhotoPublic } from "@/lib/api/staff-photos";
import { PhotoAiSummary, PhotoWithBoxes, photoView } from "@/features/staff/photo-ai";
import { PhotoCaptureMeta, staffStamp } from "@/features/staff/photo-capture";
import type { Incident, Observation } from "@/types";
import { useT } from "@/lib/i18n";
import { PlaceText } from "@/components/ui/place-text";
import { useWhere } from "@/hooks/use-where";
import { TriagePanel } from "@/features/staff/triage-panel";
import { getIncidentTriage, points, sourceWord, triageWord } from "@/lib/api/triage";
import { areaText, roadText } from "@/lib/where";
import { severityWord, stateWord, statusWord } from "@/lib/staff-labels";
import { InspectorOfficial } from "@/features/staff/inspector-official";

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
  const where = useWhere(incident.location.latitude, incident.location.longitude);
  const triage = useQuery({ queryKey: ["triage", incident.id], queryFn: () => getIncidentTriage(incident.id), enabled: !isDemoData, retry: false, staleTime: 15_000 });
  const photoQuery = useQuery({ queryKey: ["inspector-photos", incident.id], queryFn: () => getInspectorReports(incident.id), enabled: !isDemoData, retry: false, staleTime: 15_000 });
  const photos = photoQuery.data ? allPhotos(photoQuery.data) : [];
  const canWrite = writeRoles.has(role);
  const canPublish = publishRoles.has(role);
  const act = (message: string) => { setNotice(message); window.setTimeout(() => setNotice(""), 4000); };
  const execute = async (operation: Promise<unknown>, message: string): Promise<boolean> => { try { await operation; act(message); void queries.invalidateQueries({ queryKey: ["civix"] }); return true; } catch (error) { act(error instanceof Error ? error.message : t("insMsgFailed")); return false; } };
  const verify = async () => { await execute(reviewIncident(incident.id, "CONFIRMED", "Confirmed from displayed evidence"), t("insMsgVerified")); setReviewState("VERIFIED"); };
  const suppress = async () => { if (!reason || explanation.trim().length < 8) return; await execute(changeIncidentVisibility(incident.id, "SUPPRESSED", reason, explanation), t("insMsgSuppressed")); setPublicState("SUPPRESSED"); setSuppressOpen(false); };
  const needsPhoto = !isDemoData;
  const choosePhoto = (file: File | null) => {
    setPhotoProblem("");
    if (file && !UPLOAD_TYPES.includes(file.type)) { setAfterPhoto(null); setPhotoProblem(t("insPhotoType")); return; }
    if (file && file.size > MAX_UPLOAD_BYTES) { setAfterPhoto(null); setPhotoProblem(t("insPhotoLarge")); return; }
    setAfterPhoto(file);
  };
  const canResolve = Boolean(resolutionType) && note.trim().length >= 4 && (!needsPhoto || afterPhoto !== null) && !resolving;
  // The photo is uploaded first; the incident is only marked resolved if both steps work.
  const resolve = async () => {
    if (!canResolve) return;
    setResolving(true);
    const done = await execute((async () => { const photoId = afterPhoto ? await uploadMediaAsset(afterPhoto) : undefined; await resolveIncident(incident.id, resolutionType, note, photoId); })(), t("insMsgResolved"));
    setResolving(false);
    if (done) { setResolvedOpen(false); setPublicState("RESOLVED"); setAfterPhoto(null); }
  };

  const split = async (observationId: string) => {
    if (!reasonOk(splitReason)) return;
    setSplitting(true);
    const done = await execute(splitReport(observationId, splitReason.trim()), t("insMsgSplit"));
    setSplitting(false);
    if (done) { setSplitId(undefined); setSplitReason(""); }
  };

  return <aside className="inspector" aria-label="Incident inspector">
    <header><div><div className="flex flex-wrap gap-2"><StatePill label={severityWord(lang, incident.severity)} tone={incident.severity === "critical" ? "danger" : "warning"} /><StatePill label={stateWord(lang, reviewState)} tone={reviewState === "VERIFIED" ? "success" : "neutral"} /></div><h2>{incident.title}</h2><p><MapPin size={15} className="deco" aria-hidden /><PlaceText lat={incident.location.latitude} lon={incident.location.longitude} line coordinates={false} /></p></div><button onClick={() => setSelectedIncidentId(undefined)} className="icon-button" aria-label="Close incident inspector" title={t("closeInspector")}><X /></button></header>
    {notice && <div className="action-notice" role="status"><Check size={16} className="deco" aria-hidden />{notice}</div>}
    <div className="inspector-scroll">
      <InspectorSection title={t("inspOverview")}>
        <div className="metric-grid"><Metric label={t("metricPriority")} value={triage.data ? (triage.data.priority.value == null ? triageWord("notScored", lang) : `${points(triage.data.priority.value)} · ${sourceWord(triage.data.priority, lang)}`) : incident.priorityScore == null ? t("notScored") : `${Math.round(incident.priorityScore * 100)}`} /><Metric label={t("metricConfidence")} value={incident.confidence == null ? t("notScored") : `${Math.round(incident.confidence * 100)}%`} /><Metric label={t("metricEvidence")} value={`${incident.observationCount}`} /><Metric label={t("metricStatus")} value={statusWord(lang, incident.status)} /></div>
        <dl className="details"><dt>{t("insLocation")}</dt><dd><PlaceText lat={incident.location.latitude} lon={incident.location.longitude} /></dd><dt>{t("insFirstSeen")}</dt><dd>{new Date(incident.firstDetected).toLocaleString()}</dd><dt>{t("insLastConfirmed")}</dt><dd>{new Date(incident.updatedAt).toLocaleString()}</dd><dt>{t("insRoad")}</dt><dd>{where.data?.road ? roadText(where.data.road, lang) : where.data?.near_road ? `${t("insNearRoad")} ${roadText(where.data.near_road, lang)}` : incident.road ?? t("insNoNamedRoad")}</dd></dl>
      </InspectorSection>
      {(incident.evidence?.length ?? 0) > 0 && <InspectorSection title={t("inspEvidence")} icon={FileImage}>
        <div className="evidence-grid">{incident.evidence?.map((evidence) => <article key={evidence.id} className="evidence-card"><div className="evidence-thumb"><FileImage /><span>{evidence.kind}</span></div><strong>{evidence.source}</strong><small>{evidence.verification}</small><time>{new Date(evidence.timestamp).toLocaleString()}</time></article>)}</div>
      </InspectorSection>}
      {!isDemoData && <InspectorSection title={t("inspEvidence") + " · " + t("insPhotos")} icon={Eye}>
        {photoQuery.isError && <p className="policy-note" role="status">{t("insPhotosFailed")}</p>}
        {photoQuery.isSuccess && photos.length === 0 && <p className="policy-note">{t("insNoPhotos")}</p>}
        <p className="policy-note" style={{ marginTop: 0 }}>{t("insShowPublicHelp")}</p>
        {photos.map((photo) => { const report = photoQuery.data?.find((r) => r.observation_id === photo.observationId); const view = photoView(report?.photo_ai, photo.media_asset_id); const boxes = view?.status === "assessed" ? view.detections : []; return <div key={photo.media_asset_id} className="photo-ai-card" data-media-asset-id={photo.media_asset_id}>
          {photo.url ? <PhotoWithBoxes url={photo.url} alt={t("insPhotos")} detections={boxes} lang={lang} stamp={staffStamp(photo.capture, lang)} /> : <FileImage />}
          <PhotoCaptureMeta capture={photo.capture} url={photo.url} lang={lang} name={`civix-${incident.id.slice(0, 8)}-${photo.media_asset_id.slice(0, 8)}`} />
          {view && <PhotoAiSummary view={view} lang={lang} />}
          <label style={{ display: "flex", alignItems: "center", gap: 8, minHeight: 44, fontSize: 14 }}>
            <input type="checkbox" role="switch" checked={photo.shown_publicly} disabled={!canPublish} aria-label={t("insShowPublic")} style={{ width: 22, height: 22 }}
              onChange={(event) => { const show = event.target.checked; void execute(setPhotoPublic(incident.id, photo.media_asset_id, show).then(() => photoQuery.refetch()), show ? t("insMsgPhotoOn") : t("insMsgPhotoOff")); }} />
            <span><strong>{t("insShowPublic")}</strong><small style={{ display: "block" }}>{photo.shown_publicly ? t("insPhotoShown") : t("insPhotoHidden")}</small></span>
          </label>
        </div>; })}
      </InspectorSection>}
      {!isDemoData && reports.length > 1 && <InspectorSection title={t("insReportsIn", { n: reports.length })} icon={FileImage}>
        <p className="policy-note" style={{ marginTop: 0, marginBottom: 8 }}>{t("insSplitHelp")}</p>
        {reports.map((report) => <div key={report.id} className="workflow-card" style={{ gridTemplateColumns: "1fr" }}>
          <div><strong>{report.indicator}</strong><small style={{ display: "block" }}>{new Date(report.timestamp).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" })} · {report.locationName}</small></div>
          {splitId === report.id
            ? <div className="form-panel"><label>{t("insSplitReason")}<textarea value={splitReason} onChange={(event) => setSplitReason(event.target.value)} /></label><button disabled={!reasonOk(splitReason) || splitting} onClick={() => split(report.id)}>{t("insSplitBtn")}</button></div>
            : <button disabled={!canWrite} onClick={() => { setSplitId(report.id); setSplitReason(""); }}>{t("insSplitOpen")}</button>}
        </div>)}
      </InspectorSection>}
      {/* Only when there is a stored assessment; photo AI results for real reports are shown under each photo. */}
      {incident.aiAssessment && <InspectorSection title={t("inspAi")} icon={Brain}>
        <div className="ai-card"><div><strong>{incident.aiAssessment?.classification.replaceAll("_", " ")}</strong><span>{t("insPctConfidence", { p: Math.round((incident.aiAssessment?.confidence ?? 0) * 100) })}</span></div><p>{incident.aiAssessment?.characteristics.join(" · ")}</p><p className="uncertainty"><AlertTriangle size={14} className="deco" aria-hidden />{t("insUncertainty")} {incident.aiAssessment?.uncertainty}</p><small>{t("insOriginalKept", { model: incident.aiAssessment?.modelVersion ?? "" })}</small></div>
      </InspectorSection>}
      <InspectorSection title={t("inspContext")}>
        <div className="context-list"><p data-testid="inspector-admin-area"><strong>{(where.data && areaText(where.data, lang)) || incident.ward || (where.isLoading ? "…" : t("insAreaUnknown"))}</strong><span>{t("insAdminArea")}</span></p><p><strong>{incident.nearbyFacilities.join(", ") || t("insNoFacilities")}</strong><span>{t("insNearby")}</span></p><p><strong>{incident.roadImpact?.state ?? t("insNoRestriction")}</strong><span>{t("insRoadAccess")} · {incident.roadImpact?.confidence ? t("insPctConfidence", { p: Math.round(incident.roadImpact.confidence * 100) }) : t("insNotAffected")}</span></p></div>
      </InspectorSection>
      {isDemoData ? (incident.priorityScore != null && incident.riskFactors.length > 0 && <InspectorSection title={t("inspWhy")}>
        {incident.riskFactors.map((factor, index) => <div className="priority-factor" key={factor}><span>{factor}</span><div><i style={{ width: `${Math.max(42, 92 - index * 17)}%` }} /></div></div>)}
        <p className="policy-note">{t("insPolicy")}</p>
      </InspectorSection>) : <InspectorSection title={t("metricPriority")}><TriagePanel incidentId={incident.id} lang={lang} canSet={canWrite} /></InspectorSection>}
      <InspectorSection title={t("inspReview")} icon={ShieldCheck}>
        {!canWrite && <p className="permission-note"><ShieldCheck size={15} className="deco" aria-hidden />{t("readOnlyRole")}</p>}
        <div className="button-grid"><button disabled={!canWrite} onClick={verify} className="primary-action">{t("btnVerify")}</button><button disabled={!canWrite} onClick={() => setOverrideOpen(!overrideOpen)}>{t("btnModify")}</button><button disabled={!canWrite} onClick={() => document.getElementById("official-actions")?.scrollIntoView({ block: "center" })}>{t("btnReject")}</button><button disabled={!canWrite} onClick={() => execute(reviewIncident(incident.id, "NEEDS_EVIDENCE", "Additional independent evidence requested"), t("insMsgEvidence"))}>{t("insRequestEvidence")}</button></div>
        {overrideOpen && <div className="form-panel"><label>{t("insCorrectedCategory")}<select defaultValue={incident.category}><option>{incident.category}</option><option>ROAD_OBSTRUCTION</option><option>WATERLOGGING</option><option>FLOOD</option></select></label><label>{t("insCorrectedSeverity")}<select defaultValue={incident.severity}><option>critical</option><option>high</option><option>moderate</option><option>low</option></select></label><label>{t("insOverrideNote")}<textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder={t("insOverridePlaceholder")} /></label><button disabled={note.trim().length < 8} onClick={() => { setOverrideOpen(false); act(t("insMsgCorrection")); }}>{t("insSaveCorrection")}</button></div>}
      </InspectorSection>
      {!isDemoData && <div id="official-actions"><InspectorSection title={t("offTitle")} icon={ShieldCheck}>
        <InspectorOfficial incidentId={incident.id} enabled={canPublish} onDone={act} />
      </InspectorSection></div>}
      <InspectorSection title={t("inspVisibility")} icon={Eye}>
        <div className="public-state"><span>{t("insPublicState")}</span><strong>{stateWord(lang, publicState)}</strong></div>
        <div className="citizen-preview"><small>{t("insCitizensSee")}</small><strong>{publicState === "PRIVATE_REVIEW" || publicState === "SUPPRESSED" ? t("insNotPublic") : `${incident.title} · ${reviewState === "VERIFIED" ? t("insVerifiedByMun") : t("insNotVerified")}`}</strong></div>
        <label>{t("insChangePublic")}<select disabled={!canPublish} value={publicState} onChange={(event) => { const value = event.target.value as typeof publicState; if (value === "SUPPRESSED") setSuppressOpen(true); else setPublicState(value); }}><option>PRIVATE_REVIEW</option><option>COMMUNITY_REPORTED</option><option value="AI_PROVISIONAL">{stateWord(lang, "AI_PROVISIONAL")}</option><option>VERIFIED_PUBLIC</option><option>PUBLIC_ALERT</option><option>SUPPRESSED</option><option>RESOLVED</option></select></label>
        {suppressOpen && <div className="form-panel danger-form"><label>{t("insSuppressReason")}<select value={reason} onChange={(event) => setReason(event.target.value)}><option value="">{t("insSelectReason")}</option><option value="PRIVACY">{t("insPrivacy")}</option><option value="DUPLICATE">{t("insDuplicate")}</option><option value="PUBLIC_SAFETY">{t("insPublicSafety")}</option></select></label><label>{t("insPublicExplanation")}<textarea value={explanation} onChange={(event) => setExplanation(event.target.value)} placeholder={t("insExplainPlaceholder")} /></label><button disabled={!reason || explanation.trim().length < 8} onClick={suppress}>{t("insRecordSuppression")}</button></div>}
      </InspectorSection>
      <InspectorSection title={t("inspResponse")} icon={Navigation}>
        <div className="workflow-card"><AlertTriangle className="deco" aria-hidden /><div><strong>{t("insDraftAlert")}</strong><p>{t("insDraftBody", { what: incident.title.toLowerCase(), where: incident.locationName })}</p><small>{t("insDraftTarget", { n: incident.observationCount })}</small></div><button disabled={!canPublish || reviewState !== "VERIFIED"} onClick={() => execute(draftApproveAndPublishAlert(incident.id, t("insDraftBody", { what: incident.title.toLowerCase(), where: incident.locationName }), incident.severityScore ?? 0), t("insMsgAlert"))}>{t("insApprovePublish")}</button></div>
        {incident.roadImpact && <div className="workflow-card"><Navigation className="deco" aria-hidden /><div><strong>{incident.roadImpact.state} · {incident.roadImpact.segments.join(", ")}</strong><p>{t("insAlternative", { m: incident.roadImpact.addedMinutes ?? 0 })}</p></div><button disabled={!canPublish || reviewState !== "VERIFIED"} onClick={() => act(t("insMsgRoad"))}>{t("insApproveRestriction")}</button></div>}
        <div className="workflow-card"><Users className="deco" aria-hidden /><div><strong>{incident.assignment?.team ?? t("unassigned")}</strong><p>{incident.assignment ? (incident.assignment.notes || (incident.assignment.dueAt ? t("insDue", { when: new Date(incident.assignment.dueAt).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kathmandu" }) }) : t("insAssigned"))) : t("insAssignHelp")}{incident.assignedAuthority ? ` ${t("insOffice", { office: incident.assignedAuthority })}` : ""}</p></div><label style={{ gridColumn: "2", display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>{t("insTeam")}<select value={team} disabled={!canWrite} onChange={(event) => setTeam(event.target.value)} style={{ minHeight: 44, border: "1px solid #d5d5d5", borderRadius: 7, padding: "0 6px" }}>{TEAMS.map((name) => <option key={name}>{name}</option>)}</select></label>{incident.status === "ASSIGNED" && <button disabled={!canWrite} onClick={() => execute(startIncidentWork(incident.id, "Crew started work on site"), t("insMsgWork"))}>{t("btnStartWork")}</button>}<button disabled={!canWrite} onClick={() => execute(assignIncident(incident.id, team, "Confirm access and update within 30 minutes"), t("insMsgAssigned", { team }))}>{t("insAssignTeam")}</button></div>
      </InspectorSection>
      <InspectorSection title={t("inspResolution")} icon={Clock}>
        <button disabled={!canWrite} onClick={() => setResolvedOpen(!resolvedOpen)} className="resolve-button">{t("btnMarkResolved")} <ChevronDown size={15} /></button>{!isDemoData && incident.status !== "IN_PROGRESS" && <p className="policy-note">{t("insOnlyInProgress")}</p>}
        {resolvedOpen && <div className="form-panel"><label>{t("insResolutionType")}<select value={resolutionType} onChange={(event) => setResolutionType(event.target.value)}><option value="">{t("insSelectResolution")}</option><option>CLEARED</option><option>REPAIRED</option><option>FALSE_REPORT</option><option>NATURALLY_SUBSIDED</option></select></label><label>{t("insResolutionNotes")}<textarea value={note} onChange={(event) => setNote(event.target.value)} placeholder={t("insResolutionPlaceholder")} /></label><label>{t("insAfterPhoto")} {needsPhoto ? t("insRequired") : t("insOptionalDemo")}<input type="file" accept={UPLOAD_TYPES.join(",")} onChange={(event) => choosePhoto(event.target.files?.[0] ?? null)} /></label>{afterPhoto && <p role="status">{t("insWillUpload", { name: afterPhoto.name })}</p>}{photoProblem && <p role="alert">{photoProblem}</p>}<button disabled={!canResolve} onClick={resolve}>{t("insResolveBtn")}</button></div>}
      </InspectorSection>
    </div>
  </aside>;
}

function InspectorSection({ title, icon: Icon, children }: { title: string; icon?: typeof Brain; children: React.ReactNode }) { return <section className="inspector-section"><h3>{Icon && <Icon size={16} className="deco" aria-hidden />}{title}</h3>{children}</section>; }
function Metric({ label, value }: { label: string; value: string }) { return <div><span>{label}</span><strong>{value}</strong></div>; }
function StatePill({ label, tone }: { label: string; tone: string }) { return <span className={`state-pill ${tone}`}>{label.replaceAll("_", " ")}</span>; }
