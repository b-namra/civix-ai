"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleUserRound, ChevronDown, ExternalLink, LogOut, MapPinned, Search } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { CommandPalette } from "@/components/shell/command-palette";
import { useCivixDataset } from "@/hooks/use-civix";
import { isDemoData } from "@/lib/api/client";
import { whoAmI } from "@/lib/api/alerts";
import { ApiError } from "@/lib/api/http";
import { officialToken } from "@/lib/api/road-updates";
import { isStaffRole, staffSignOut } from "@/lib/api/staff-session";
import { StaffEventsBridge } from "@/components/shell/staff-events-bridge";
import { useStreamState } from "@/lib/api/staff-events";
import { LangToggle } from "@/components/ui/lang-toggle";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { useT, type WordKey } from "@/lib/i18n";

export const STAFF_NAV: ReadonlyArray<readonly [WordKey, string]> = [["navCommand", "/staff"], ["navIncidents", "/staff/incidents"], ["navLiveMap", "/staff/map"], ["navRoads", "/staff/roads"], ["navAlerts", "/staff/alerts"], ["navAnalytics", "/staff/analytics"], ["navAdmin", "/staff/admin"]];

const subscribe = (l: () => void) => { window.addEventListener("storage", l); window.addEventListener("civix-auth", l); return () => { window.removeEventListener("storage", l); window.removeEventListener("civix-auth", l); }; };
const clock = (ms: number) => new Date(ms).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "Asia/Kathmandu" });

/** How fresh the staff data is: live while the event stream is connected, otherwise polled. */
function Freshness() {
  const { t } = useT();
  const { dataUpdatedAt, isFetching, isError } = useCivixDataset();
  const stream = useStreamState();
  return <span role="status" aria-label="Data freshness" title={isError ? t("notUpdating") : stream === "live" ? t("streamLive") : dataUpdatedAt ? t("liveUpdated", { time: clock(dataUpdatedAt) }) : t("loadingDots")} className="flex items-center gap-1.5 whitespace-nowrap rounded-full bg-slate-100 px-2.5 py-2 text-xs font-semibold text-ink-muted">
    <span className={`h-2 w-2 rounded-full ${isError ? "bg-status-closed" : isFetching ? "bg-status-caution" : "bg-status-open"}`} aria-hidden />
    <span className="hidden 2xl:inline">{isError ? t("notUpdating") : stream === "live" ? t("streamLive") : dataUpdatedAt ? t("liveUpdated", { time: clock(dataUpdatedAt) }) : t("loadingDots")}</span>
  </span>;
}

function Chrome({ children }: { children: ReactNode }) {
  const { t } = useT();
  const pathname = usePathname();
  const router = useRouter();
  const queries = useQueryClient();
  const { setCommandOpen, role, setRole } = useWorkspace();
  const me = useQuery({ queryKey: ["staff-me"], queryFn: whoAmI, enabled: !isDemoData, retry: false, staleTime: 60_000 });
  useEffect(() => { const handler = (event: KeyboardEvent) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setCommandOpen(true); } }; window.addEventListener("keydown", handler); return () => window.removeEventListener("keydown", handler); }, [setCommandOpen]);
  const active = (href: string) => href === "/staff" ? pathname === "/staff" : pathname.startsWith(href);
  const signOut = async () => { await staffSignOut(); queries.clear(); router.replace("/staff/sign-in"); };
  return <div className="municipal-shell">
    <header className="product-header">
      <Link href="/staff" className="product-brand"><span><MapPinned /></span><strong>Civix</strong><small>{t("staffDashboard")}</small></Link>
      <nav aria-label="Staff navigation">{STAFF_NAV.map(([key, href]) => <Link key={href} href={href} aria-current={active(href) ? "page" : undefined} className={active(href) ? "active" : ""}>{t(key)}</Link>)}</nav>
      <div className="header-actions">
        <Freshness />
        <ThemeToggle className="hidden lg:inline-block" />
        <LangToggle className="hidden sm:inline-flex" />
        <button onClick={() => setCommandOpen(true)} aria-label="Open command search"><Search /></button>
        {isDemoData && <label className="role-select"><CircleUserRound /><select aria-label="Preview operator role" value={role} onChange={(event) => setRole(event.target.value as typeof role)}><option>MUNICIPAL_ADMIN</option><option>REVIEWER</option><option>OPERATOR</option><option>VIEWER</option></select><ChevronDown /></label>}
        {me.data && <span className="hidden whitespace-nowrap text-xs font-semibold text-ink 2xl:block" aria-label="Signed in as">{me.data.display_name ?? me.data.username}<small className="block font-normal text-ink-muted">{me.data.role.replaceAll("_", " ").toLowerCase()}{me.data.municipality_name ? ` · ${me.data.municipality_name}` : ""}</small></span>}
        <a href="/" target="_blank" rel="noopener noreferrer" aria-label={t("viewPublicSite")} title={t("viewPublicSite")} className="flex h-9 items-center gap-1 whitespace-nowrap rounded-lg px-2 text-xs font-semibold text-brand-700 hover:bg-slate-100"><ExternalLink size={14} className="deco-wide" aria-hidden /><span className="hidden xl:inline">{t("viewPublicSite")}</span></a>
        {!isDemoData && <button onClick={() => void signOut()} aria-label={t("signOut")}><LogOut /></button>}
      </div>
    </header>
    <StaffEventsBridge />
    <main>{children}</main>
    <CommandPalette />
  </div>;
}

/**
 * Every /staff page needs a staff session. No session sends you to the staff sign-in page;
 * a citizen account is refused with a message; an expired one asks again.
 */
export function StaffShell({ children }: { children: ReactNode }) {
  const { t } = useT();
  const pathname = usePathname();
  const router = useRouter();
  const queries = useQueryClient();
  const token = useSyncExternalStore(subscribe, () => officialToken.get() ?? "", () => "");
  const [mounted, setMounted] = useState(false);
  useEffect(() => { const t = setTimeout(() => setMounted(true), 0); return () => clearTimeout(t); }, []);
  const onSignIn = pathname === "/staff/sign-in";
  const me = useQuery({ queryKey: ["staff-me", token], queryFn: whoAmI, enabled: !isDemoData && !!token && !onSignIn, retry: false, staleTime: 60_000 });
  const citizen = !!me.data && !isStaffRole(me.data.role);
  const expired = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (isDemoData || onSignIn || !mounted) return;
    if (!token) router.replace(`/staff/sign-in?next=${encodeURIComponent(pathname)}`);
    else if (citizen) { officialToken.clear(); queries.clear(); router.replace("/staff/sign-in?reason=citizen"); }
    else if (expired) { officialToken.clear(); queries.clear(); router.replace("/staff/sign-in?reason=expired"); }
  }, [token, citizen, expired, onSignIn, mounted, pathname, router, queries]);
  // A staff request the server answers with 401 means the session ended.
  useEffect(() => {
    if (isDemoData) return;
    return queries.getQueryCache().subscribe((event) => {
      const error = event.type === "updated" && event.action.type === "error" ? event.action.error : null;
      if (error instanceof ApiError && error.status === 401 && !onSignIn) { officialToken.clear(); router.replace("/staff/sign-in?reason=expired"); }
    });
  }, [queries, router, onSignIn]);

  if (onSignIn) return <>{children}</>;
  if (!isDemoData && (!mounted || !token || me.isPending || citizen || expired)) return <div role="status" aria-label="Checking your staff session" className="grid min-h-dvh place-items-center bg-canvas text-sm text-ink-muted">{t("checkingSession")}</div>;
  return <Chrome>{children}</Chrome>;
}
