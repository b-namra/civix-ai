"use client";

import { useLang } from "@/lib/i18n";
import { lt } from "@/lib/legacy-words";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { signIn, signUp } from "@/lib/api/alerts";
import { ApiError } from "@/lib/api/http";
import { Button, Card } from "@/components/ui/kit";
import { guessMunicipality, listMunicipalities, shortMunicipalityName, usernameProblem } from "@/lib/api/municipalities";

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
    if (error.code === "INVALID_SIGNUP" && error.message === "Choose a municipality.") return "Choose your municipality from the list.";
    if (error.status === 422) return "Check the details. The password needs at least 10 characters.";
  }
  return "Something went wrong. Try again.";
}

/** Sign in, or create a citizen account (the server never lets a sign-up pick a role). */
export function SignInPanel({ onDone, title, reason }: { onDone: () => void; title?: string; reason?: string }) {
  const lang = useLang();
  const [mode, setMode] = useState<"in" | "up">("in");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [municipality, setMunicipality] = useState("");
  const chosenByPerson = useRef(false);
  const signingUp = mode === "up";
  const municipalities = useQuery({ queryKey: ["municipalities"], queryFn: ({ signal }) => listMunicipalities(signal), enabled: signingUp, staleTime: 10 * 60_000, retry: 1 });
  const choices = municipalities.data ?? [];
  // Pre-select from the browser's location, only if the person allows it and has not chosen yet.
  useEffect(() => {
    if (!signingUp || choices.length === 0 || chosenByPerson.current || typeof navigator === "undefined" || !navigator.geolocation) return;
    let cancelled = false;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        void guessMunicipality({ lat: pos.coords.latitude, lon: pos.coords.longitude }, choices).then((code) => {
          if (!cancelled && code && !chosenByPerson.current) setMunicipality(code);
        });
      },
      () => { /* not allowed or no fix: the server's default municipality is used */ },
      { timeout: 10_000, maximumAge: 300_000 },
    );
    return () => { cancelled = true; };
  }, [signingUp, municipalities.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const nameProblem = signingUp ? usernameProblem(username) : null;
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true); setProblem(undefined);
    try {
      if (mode === "in") await signIn(username, password); else await signUp({ username, password, municipalityCode: municipality || undefined });
      onDone();
    } catch (error) { setProblem(problemText(error)); } finally { setBusy(false); }
  };
  return <Card className="flex max-w-md flex-col gap-3">
    <section aria-label={mode === "in" ? lt(lang, "Sign in") : lt(lang, "Create an account")} className="flex flex-col gap-3">
      <h2 className="text-lg font-bold">{mode === "in" ? (title ?? lt(lang, "Sign in")) : lt(lang, "Create an account")}</h2>
      <p className="text-sm text-ink-muted">{reason ?? lt(lang, "You need an account for this. A new account here is always a citizen account.")}</p>
      <label className="text-sm font-semibold">{lt(lang, "Username")}<input className={`${inputClass} mt-1`} value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" aria-invalid={nameProblem ? true : undefined} aria-describedby={nameProblem ? "username-problem" : undefined} />
        {nameProblem && <span id="username-problem" role="alert" className="mt-1 block text-sm font-semibold text-status-closed">{nameProblem}</span>}</label>
      <label className="text-sm font-semibold">{lt(lang, "Password")}<input className={`${inputClass} mt-1`} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "in" ? "current-password" : "new-password"} /></label>
      {signingUp && <label className="text-sm font-semibold">{lt(lang, "Municipality")}
        <select className={`${inputClass} mt-1`} value={municipality} onChange={(e) => { chosenByPerson.current = true; setMunicipality(e.target.value); }}>
          <option value="" disabled>{municipalities.isPending ? lt(lang, "Loading municipalities…") : lt(lang, "Choose your municipality")}</option>
          {choices.map((m) => <option key={m.code} value={m.code}>{shortMunicipalityName(m.name)}</option>)}
        </select>
        <span className="mt-1 block text-xs font-normal text-ink-muted">{municipalities.isError ? lt(lang, "Could not load the list of municipalities. Check your connection and try again.") : lt(lang, "We preselect it from your location if you allow it. You can change it.")}</span>
      </label>}
      {problem && <p role="alert" className="text-sm font-semibold text-status-closed">{lt(lang, problem)}</p>}
      <Button busy={busy} disabled={username.trim().length < 3 || !password || nameProblem !== null || (signingUp && !municipality)} onClick={submit}>{mode === "in" ? lt(lang, "Sign in") : lt(lang, "Create account")}</Button>
      <Button variant="ghost" onClick={() => { setMode(mode === "in" ? "up" : "in"); setProblem(undefined); }}>{mode === "in" ? lt(lang, "Create a new account") : lt(lang, "I already have an account")}</Button>
    </section>
  </Card>;
}
