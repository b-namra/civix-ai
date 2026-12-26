import type { Metadata } from "next";
import { StaffShell } from "@/components/shell/staff-shell";

export const metadata: Metadata = { title: "Civix · Staff dashboard", robots: { index: false, follow: false } };

export default function StaffLayout({ children }: { children: React.ReactNode }) { return <StaffShell>{children}</StaffShell>; }
