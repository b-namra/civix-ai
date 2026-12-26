"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, ErrorState } from "@/components/ui/kit";
import { getRules, putRules, type Rules } from "@/lib/api/official";
import { useT } from "@/lib/i18n";
import { why } from "@/features/staff/alert-form";
import { AdminPage, field } from "./admin-gate";

export function RoutingRules() {
  const { t } = useT();
  const rules = useQuery({ queryKey: ["admin-rules"], queryFn: getRules, retry: false });
  return <AdminPage title={t("admRules")} help={t("admRulesText")}>
    {rules.isError ? <ErrorState title={t("admLoadFailed")} onRetry={() => void rules.refetch()} /> : rules.data && <RuleEditor key={rules.data.version} rules={rules.data} />}
  </AdminPage>;
}

function RuleEditor({ rules }: { rules: Rules }) {
  const { t } = useT();
  const client = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(rules.editable).map(([k, v]) => [k, String(v.value)])));
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => Number(v) !== rules.editable[k]!.value).map(([k, v]) => [k, Number(v)]));
  const outOfRange = Object.entries(changed).some(([k, v]) => !Number.isFinite(v) || v < rules.editable[k]!.min || v > rules.editable[k]!.max);
  const save = useMutation({
    mutationFn: () => putRules(changed, reason.trim()),
    onSuccess: () => { setMessage({ ok: true, text: t("admSaved") }); void client.invalidateQueries({ queryKey: ["admin-rules"] }); },
    onError: (e) => setMessage({ ok: false, text: t("admFailed", { why: why(e) }) }),
  });
  return <Card className="flex flex-col gap-3"><p className="text-xs text-ink-muted">{t("admRuleVersion", { v: rules.version })}{rules.note ? ` · ${rules.note}` : ""}</p>
    <ul className="flex flex-col gap-3">{Object.entries(rules.editable).map(([name, rule]) => <li key={name} className="grid gap-1 sm:grid-cols-[14rem_9rem_1fr] sm:items-center">
      <label htmlFor={`rule-${name}`} className="text-sm font-semibold">{name}<span className="block text-xs font-normal text-ink-muted">{rule.unit}</span></label>
      <input id={`rule-${name}`} className={field} inputMode="decimal" value={values[name]} onChange={(e) => { setValues({ ...values, [name]: e.target.value }); setMessage(undefined); }} aria-invalid={Number(values[name]) < rule.min || Number(values[name]) > rule.max} />
      <span className="text-xs text-ink-muted">{rule.description} ({rule.min}–{rule.max}; {t("admRuleDefault", { v: rule.default })}){rule.changed ? ` · ${t("admRuleChanged")}` : ""}</span></li>)}</ul>
    <label className="text-sm font-semibold">{t("admRuleReason")}<input className={`${field} mt-1`} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
    {message && <p role={message.ok ? "status" : "alert"} className={`text-sm font-semibold ${message.ok ? "text-status-open" : "text-status-closed"}`}>{message.text}</p>}
    <Button className="self-start" disabled={Object.keys(changed).length === 0 || outOfRange || reason.trim().length < 5} busy={save.isPending} onClick={() => save.mutate()}>{t("admRuleSave")}</Button></Card>;
}
