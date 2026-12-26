"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { Button, Card } from "@/components/ui/kit";
import { inputClass, problemText } from "@/features/account/sign-in-panel";
import { NotStaffError, staffSignIn } from "@/lib/api/staff-session";
import { LangToggle } from "@/components/ui/lang-toggle";
import { useT, type WordKey } from "@/lib/i18n";
import { ApiError } from "@/lib/api/http";

const REASONS: Record<string, WordKey> = { citizen: "citizenAccountMsg", expired: "sessionEndedMsg" };

function Form() {
  const { t } = useT();
  const router = useRouter();
  const params = useSearchParams();
  const queries = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const reasonKey = REASONS[params.get("reason") ?? ""];
  const reason = reasonKey ? t(reasonKey) : undefined;
  const next = params.get("next");
  const submit = async () => {
    setBusy(true); setProblem(undefined);
    try {
      await staffSignIn(username, password);
      void queries.invalidateQueries();
      router.replace(next && next.startsWith("/staff") ? next : "/staff");
    } catch (error) { setProblem(error instanceof NotStaffError ? t("citizenAccountMsg") : error instanceof ApiError && error.code === "LOGIN_FAILED" ? t("wrongLogin") : problemText(error)); }
    finally { setBusy(false); }
  };
  return <Card className="flex w-full max-w-md flex-col gap-3">
    <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); if (username.trim() && password) void submit(); }}>
      <label className="text-sm font-semibold">{t("usernameWord")}<input className={`${inputClass} mt-1`} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
      <label className="text-sm font-semibold">{t("passwordWord")}<input className={`${inputClass} mt-1`} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
      {(problem ?? reason) && <p role="alert" className="text-sm font-semibold text-status-closed">{problem ?? reason}</p>}
      <Button busy={busy} disabled={!username.trim() || !password} onClick={submit}>{t("signInWord")}</Button>
    </form>
  </Card>;
}

/** The staff dashboard's own sign-in page: no sign-up, and citizen accounts are refused. */
export function StaffSignIn() {
  const { t } = useT();
  return <div className="flex min-h-dvh flex-col items-center justify-center gap-5 bg-canvas p-6">
    <div className="flex max-w-md flex-col items-center gap-2 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-full bg-brand-50 text-brand-600"><ShieldCheck /></span>
      <h1 className="text-xl font-bold">{t("staffSignInTitle")}</h1>
      <p className="text-sm text-ink-muted">{t("staffSignInHelp")}</p>
    </div>
    <Suspense fallback={null}><Form /></Suspense>
    <LangToggle />
    <a href="/" target="_blank" rel="noopener noreferrer" className="text-sm font-semibold text-brand-700 underline">{t("viewPublicSite")}</a>
  </div>;
}
