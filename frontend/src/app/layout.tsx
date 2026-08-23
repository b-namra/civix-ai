import type { Metadata } from "next";
import "./globals.css";
import { Providers } from "@/app/providers";
import { AppShell } from "@/components/shell/app-shell";

export const metadata: Metadata = { title: "CIVIX AI · Urban Intelligence", description: "Real-time urban intelligence and emergency operations platform" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" className="dark"><body><Providers><AppShell>{children}</AppShell></Providers></body></html>;
}
