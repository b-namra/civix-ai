"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { Button, Card } from "@/components/ui/kit";
import { inputClass } from "@/features/account/sign-in-panel";
import { DELETE_PHRASE, deleteMyAccount } from "@/lib/api/account";
import { ApiError } from "@/lib/api/http";
import { officialToken } from "@/lib/api/road-updates";
import { useT } from "@/lib/i18n";

/** Explain, ask for the password and the typed phrase, erase, then sign out (DELETE /me). */
export function DeleteAccount({ onDeleted }: { onDeleted: () => void }) {
  const { t } = useT();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const ready = password.length > 0 && phrase === DELETE_PHRASE;
  const run = async () => {
    setBusy(true); setProblem(undefined);
    try {
      await deleteMyAccount(password);
      officialToken.clear(); client.clear(); onDeleted();
    } catch (error) {
      setProblem(error instanceof ApiError && (error.status === 403 || error.code === "WRONG_PASSWORD" || error.code === "LOGIN_FAILED") ? t("deleteWrongPassword") : t("deleteFailed"));
    } finally { setBusy(false); }
  };
  return <Card className="flex flex-col gap-3 ring-status-closed/30">
    <section aria-label={t("deleteTitle")} className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-lg font-bold text-status-closed"><Trash2 size={18} aria-hidden />{t("deleteTitle")}</h2>
      <p className="text-sm text-ink-muted">{t("deleteExplain")}</p>
      {!open ? <Button variant="secondary" className="self-start" onClick={() => setOpen(true)}>{t("deleteStart")}</Button> : <>
        <label className="text-sm font-semibold">{t("deletePassword")}<input type="password" autoComplete="current-password" className={`${inputClass} mt-1`} value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        <label className="text-sm font-semibold">{t("deleteTypeIt")}<input autoComplete="off" className={`${inputClass} mt-1`} value={phrase} onChange={(e) => setPhrase(e.target.value)} /></label>
        {problem && <p role="alert" className="text-sm font-semibold text-status-closed">{problem}</p>}
        <div className="flex flex-wrap gap-2">
          <Button variant="danger" disabled={!ready} busy={busy} onClick={() => void run()}>{t("deleteConfirm")}</Button>
          <Button variant="ghost" onClick={() => { setOpen(false); setPassword(""); setPhrase(""); setProblem(undefined); }}>{t("deleteCancel")}</Button>
        </div>
      </>}
    </section>
  </Card>;
}
