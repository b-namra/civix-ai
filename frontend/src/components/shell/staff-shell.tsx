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

export const STAFF_NAV = [["Command centre", "/staff"], ["Incidents", "/staff/incidents"], ["Live map", "/staff/map"], ["Road control", "/staff/roads"], ["Alerts & warnings", "/staff/alerts"], ["Analytics", "/staff/analytics"], ["Admin", "/staff/admin"]] as const;

const subscribe = (l: () => void) => { window.addEventListener("storage", l); window.addEventListener("civix-auth", l); return () => { window.removeEventListener("storage", l); window.removeEventListener("civix-auth", l); }; };
const clock = (ms: number) => new Date(ms).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "Asia/Kathmandu" });

/** How fresh the staff data is. The server has no staff event stream yet, so it is polled. */
function Freshness() {
  const { dataUpdatedAt, isFetching, isError } = useCivixDataset();
  return <span role="status" aria-label="Data freshness" className="hidden items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-ink-muted lg:flex">
    <span className={`h-2 w-2 rounded-full ${isError ? "bg-status-closed" : isFetching ? "bg-status-caution" : "bg-status-open"}`} aria-hidden />
    {isError ? "Not updating" : dataUpdatedAt ? `Live · updated ${clock(dataUpdatedAt)}` : "Loading…"}
  </span>;
}

function Chrome({ children }: { children: ReactNode }) {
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
      <Link href="/staff" className="product-brand"><span><MapPinned /></span><strong>Civix</strong><small>Staff dashboard</small></Link>
      <nav aria-label="Staff navigation">{STAFF_NAV.map(([label, href]) => <Link key={href} href={href} aria-current={active(href) ? "page" : undefined} className={active(href) ? "active" : ""}>{label}</Link>)}</nav>
      <div className="header-actions">
        <Freshness />
        <button onClick={() => setCommandOpen(true)} aria-label="Open command search"><Search /></button>
        {isDemoData && <label className="role-select"><CircleUserRound /><select aria-label="Preview operator role" value={role} onChange={(event) => setRole(event.target.value as typeof role)}><option>MUNICIPAL_ADMIN</option><option>REVIEWER</option><option>OPERATOR</option><option>VIEWER</option></select><ChevronDown /></label>}
        {me.data && <span className="hidden text-xs font-semibold text-ink md:block" aria-label="Signed in as">{me.data.display_name ?? me.data.username}<small className="block font-normal text-ink-muted">{me.data.role.replaceAll("_", " ").toLowerCase()}{me.data.municipality_name ? ` · ${me.data.municipality_name}` : ""}</small></span>}
        <a href="/" target="_blank" rel="noopener noreferrer" className="flex h-9 items-center gap-1 rounded-lg px-2 text-xs font-semibold text-brand-700 hover:bg-slate-100"><ExternalLink size={14} aria-hidden />View public site</a>
        {!isDemoData && <button onClick={() => void signOut()} aria-label="Sign out"><LogOut /></button>}
      </div>
    </header>
    <main>{children}</main>
    <CommandPalette />
  </div>;
}

/**
 * Every /staff page needs a staff session. No session sends you to the staff sign-in page;
 * a citizen account is refused with a message; an expired one asks again.
 */
export function StaffShell({ children }: { children: ReactNode }) {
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
  if (!isDemoData && (!mounted || !token || me.isPending || citizen || expired)) return <div role="status" aria-label="Checking your staff session" className="grid min-h-dvh place-items-center bg-canvas text-sm text-ink-muted">Checking your staff session…</div>;
  return <Chrome>{children}</Chrome>;
}
