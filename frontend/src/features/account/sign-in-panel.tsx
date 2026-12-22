"use client";

import { useState } from "react";
import { signIn, signUp } from "@/lib/api/alerts";
import { ApiError } from "@/lib/api/http";
import { Button, Card } from "@/components/ui/kit";

export const inputClass = "h-11 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink placeholder:text-ink-muted/70";

/** A plain-words reason for an API failure on the citizen screens. */
export function problemText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "LOGIN_FAILED") return "Wrong username or password.";
    if (error.code === "USERNAME_TAKEN") return "That username is taken.";
    if (error.code === "TOO_MANY_ATTEMPTS") return "Too many attempts. Try again in a few minutes.";
    if (error.code === "SIGN_IN_UNAVAILABLE") return "Signing in is unavailable for a moment. Try again shortly.";
    if (error.code === "NO_ROADS") return "There are no mapped roads there, so there is nothing to follow.";
    if (error.code === "TOO_MANY_SUBSCRIPTIONS") return "Stop following an area before adding another.";
    if (error.status === 422) return "Check the details. The password needs at least 10 characters.";
  }
  return "Something went wrong. Try again.";
}

/** Sign in, or create a citizen account (the server never lets a sign-up pick a role). */
export function SignInPanel({ onDone, title, reason }: { onDone: () => void; title?: string; reason?: string }) {
  const [mode, setMode] = useState<"in" | "up">("in");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [municipality, setMunicipality] = useState(process.env.NEXT_PUBLIC_CIVIX_MUNICIPALITY ?? "");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true); setProblem(undefined);
    try {
      if (mode === "in") await signIn(username, password); else await signUp({ username, password, municipalityCode: municipality });
      onDone();
    } catch (error) { setProblem(problemText(error)); } finally { setBusy(false); }
  };
  return <Card className="flex max-w-md flex-col gap-3">
    <section aria-label={mode === "in" ? "Sign in" : "Create an account"} className="flex flex-col gap-3">
      <h2 className="text-lg font-bold">{mode === "in" ? (title ?? "Sign in") : "Create an account"}</h2>
      <p className="text-sm text-ink-muted">{reason ?? "You need an account for this. A new account here is always a citizen account."}</p>
      <label className="text-sm font-semibold">Username<input className={`${inputClass} mt-1`} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
      <label className="text-sm font-semibold">Password<input className={`${inputClass} mt-1`} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "in" ? "current-password" : "new-password"} /></label>
      {mode === "up" && <label className="text-sm font-semibold">Municipality code<input className={`${inputClass} mt-1`} value={municipality} onChange={(e) => setMunicipality(e.target.value)} /></label>}
      {problem && <p role="alert" className="text-sm font-semibold text-status-closed">{problem}</p>}
      <Button busy={busy} disabled={username.trim().length < 3 || !password} onClick={submit}>{mode === "in" ? "Sign in" : "Create account"}</Button>
      <Button variant="ghost" onClick={() => { setMode(mode === "in" ? "up" : "in"); setProblem(undefined); }}>{mode === "in" ? "Create a new account" : "I already have an account"}</Button>
    </section>
  </Card>;
}
