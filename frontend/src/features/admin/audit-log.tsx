"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Card, ErrorState } from "@/components/ui/kit";
import { API_URL } from "@/lib/api/http";
import { listAudit } from "@/lib/api/official";
import { officialToken } from "@/lib/api/road-updates";
import { useT } from "@/lib/i18n";
import { AdminPage, field } from "./admin-gate";

export function AuditLog() {
  const { t } = useT();
  const [action, setAction] = useState("");
  const [applied, setApplied] = useState("");
  const log = useQuery({ queryKey: ["admin-audit", applied], queryFn: () => listAudit({ action: applied || undefined }), retry: false });
  const download = async () => {
    const response = await fetch(`${API_URL}/admin/audit?format=csv${applied ? `&action=${encodeURIComponent(applied)}` : ""}`, { headers: { Authorization: `Bearer ${officialToken.get() ?? ""}` } });
    if (!response.ok) return;
    const url = URL.createObjectURL(await response.blob());
    const link = Object.assign(document.createElement("a"), { href: url, download: "civix-audit.csv" });
    link.click(); URL.revokeObjectURL(url);
  };
  return <AdminPage title={t("admAudit")} help={t("admAuditText")}>
    <Card className="flex flex-wrap items-end gap-2">
      <label className="min-w-56 flex-1 text-sm font-semibold">{t("admAuditAction")}<input className={`${field} mt-1`} value={action} placeholder="admin. / incident. / road_update." onChange={(e) => setAction(e.target.value)} /></label>
      <Button onClick={() => setApplied(action.trim())}>{t("admApply")}</Button>
      <Button variant="secondary" onClick={() => void download()}>{t("admAuditDownload")}</Button>
    </Card>
    {log.isError ? <ErrorState title={t("admLoadFailed")} onRetry={() => void log.refetch()} />
      : log.data && (log.data.entries.length === 0 ? <p className="text-sm text-ink-muted">{t("admAuditNone")}</p>
        : <div className="overflow-x-auto rounded-xl bg-white ring-1 ring-line"><table className="w-full text-left text-xs"><thead className="bg-slate-50 text-ink-muted"><tr><th className="p-2">{t("admAuditWhen")}</th><th className="p-2">{t("admAuditWho")}</th><th className="p-2">{t("admAuditWhat")}</th><th className="p-2">{t("admAuditWhy")}</th></tr></thead>
          <tbody>{log.data.entries.map((e, i) => <tr key={i} className="border-t border-line align-top"><td className="whitespace-nowrap p-2">{new Date(e.at).toLocaleString("en-GB", { timeZone: "Asia/Kathmandu" })}</td><td className="p-2">{e.actor_username ?? "—"}</td><td className="p-2"><b>{e.action}</b>{e.resource_type ? ` · ${e.resource_type}` : ""}{e.resource_id ? ` ${String(e.resource_id).slice(0, 8)}` : ""}</td><td className="p-2">{e.reason ?? ""}</td></tr>)}</tbody></table></div>)}
  </AdminPage>;
}
