"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { Bell, ChevronDown, CircleUserRound, MapPinned, Search } from "lucide-react";
import { useWorkspace } from "@/app/providers";
import { CommandPalette } from "@/components/shell/command-palette";
import { isDemoData } from "@/lib/api/client";
import { routePageIsDemo } from "@/lib/api/routing";

const navigation = [["City overview", "/"], ["Command centre", "/command"], ["Live map", "/map"], ["Incidents", "/incidents"], ["Safe routing", "/route"], ["Road updates", "/official"], ["Analytics", "/analytics"]] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { setCommandOpen, role, setRole } = useWorkspace();
  useEffect(() => { const handler = (event: KeyboardEvent) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setCommandOpen(true); } }; window.addEventListener("keydown", handler); return () => window.removeEventListener("keydown", handler); }, [setCommandOpen]);
  // The public screens (the live map and the alerts page) have their own citizen layout,
  // so the staff header stays off them.
  if ((pathname === "/route" && !routePageIsDemo()) || pathname === "/alerts" || pathname === "/" || pathname === "/overview") return <>{children}</>;
  return <div className="municipal-shell">
    <header className="product-header">
      <Link href="/" className="product-brand"><span><MapPinned /></span><strong>Civix</strong><small>Municipal operations</small></Link>
      <nav aria-label="Primary navigation">{navigation.map(([label, href]) => <Link key={href} href={href} className={href === "/" ? pathname === "/" ? "active" : "" : pathname.startsWith(href) ? "active" : ""}>{label}</Link>)}</nav>
      <div className="header-actions"><button onClick={() => setCommandOpen(true)} aria-label="Open command search"><Search /></button><Link href="/alerts" aria-label="Your alerts" className="notification-button"><Bell /></Link>{isDemoData && <label className="role-select"><CircleUserRound /><select aria-label="Preview operator role" value={role} onChange={(event) => setRole(event.target.value as typeof role)}><option>MUNICIPAL_ADMIN</option><option>REVIEWER</option><option>OPERATOR</option><option>VIEWER</option></select><ChevronDown /></label>}</div>
    </header>
    <main>{children}</main>
    <CommandPalette />
  </div>;
}
