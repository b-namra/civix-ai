"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { Button, Card, ErrorState } from "@/components/ui/kit";
import { getNotificationSettings, saveNotificationSettings, type NotificationSettings } from "@/lib/api/account";
import { useT, type WordKey } from "@/lib/i18n";

const KINDS: Array<[keyof NotificationSettings["alerts"], WordKey]> = [["road_reports", "notifRoad"], ["official", "notifOfficial"], ["rain", "notifRain"], ["report_updates", "notifReports"]];

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) {
  return <label className="flex min-h-11 items-center justify-between gap-3 text-sm font-semibold"><span>{label}</span>
    <input type="checkbox" role="switch" className="h-5 w-5 accent-brand-600" checked={checked} onChange={(e) => onChange(e.target.checked)} /></label>;
}

/** Which alerts to get and when the phone stays silent (GET/PUT /me/notification-settings). */
export function NotificationSettingsCard() {
  const { t } = useT();
  const query = useQuery({ queryKey: ["me-notification-settings"], queryFn: getNotificationSettings, retry: false });
  return <Card className="flex flex-col gap-2">
    <section aria-label={t("notifTitle")} className="flex flex-col gap-2">
      <h2 className="flex items-center gap-2 text-lg font-bold"><Bell size={18} className="text-brand-600" aria-hidden />{t("notifTitle")}</h2>
      <p className="text-sm text-ink-muted">{t("notifHelp")}</p>
      {query.isError ? <ErrorState title={t("notifLoadFailed")} onRetry={() => void query.refetch()} />
        : !query.data ? <p className="text-sm text-ink-muted">{t("loadingDots")}</p>
        : <SettingsForm initial={query.data} />}
    </section>
  </Card>;
}

function SettingsForm({ initial }: { initial: NotificationSettings }) {
  const { t } = useT();
  const [draft, setDraft] = useState<NotificationSettings>(initial);
  const [message, setMessage] = useState<"saved" | "failed" | null>(null);
  const save = useMutation({ mutationFn: saveNotificationSettings, onSuccess: (data) => { setDraft(data); setMessage("saved"); }, onError: () => setMessage("failed") });
  const change = (next: NotificationSettings) => { setDraft(next); setMessage(null); };
  return <>
    <Toggle label={t("notifPush")} checked={draft.push_enabled} onChange={(v) => change({ ...draft, push_enabled: v })} />
    {KINDS.map(([key, word]) => <Toggle key={key} label={t(word)} checked={draft.alerts[key]} onChange={(v) => change({ ...draft, alerts: { ...draft.alerts, [key]: v } })} />)}
    <Toggle label={t("notifQuiet")} checked={!!draft.quiet_hours} onChange={(v) => change({ ...draft, quiet_hours: v ? { start: "22:00", end: "07:00", allow_official: true } : null })} />
    {draft.quiet_hours && <div className="flex flex-wrap items-end gap-3 pl-1">
      <label className="text-sm font-semibold">{t("notifFrom")}<input type="time" className="mt-1 block h-11 rounded-xl border border-line px-3" value={draft.quiet_hours.start} onChange={(e) => change({ ...draft, quiet_hours: { ...draft.quiet_hours!, start: e.target.value } })} /></label>
      <label className="text-sm font-semibold">{t("notifTo")}<input type="time" className="mt-1 block h-11 rounded-xl border border-line px-3" value={draft.quiet_hours.end} onChange={(e) => change({ ...draft, quiet_hours: { ...draft.quiet_hours!, end: e.target.value } })} /></label>
      <div className="min-w-48 flex-1"><Toggle label={t("notifAllowOfficial")} checked={draft.quiet_hours.allow_official} onChange={(v) => change({ ...draft, quiet_hours: { ...draft.quiet_hours!, allow_official: v } })} /></div>
    </div>}
    {message === "saved" && <p role="status" className="text-sm font-semibold text-status-open">{t("notifSaved")}</p>}
    {message === "failed" && <p role="alert" className="text-sm font-semibold text-status-closed">{t("notifFailed")}</p>}
    <Button busy={save.isPending} onClick={() => save.mutate(draft)}>{t("notifSave")}</Button>
  </>;
}
