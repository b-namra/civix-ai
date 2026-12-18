import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Providers } from "@/app/providers";
import { AppShell } from "@/components/shell/app-shell";

export const metadata: Metadata = {
  title: "Civix · Municipal Command Centre",
  description: "Map-first municipal civic intelligence and response operations",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "Civix", statusBarStyle: "default" },
  icons: { icon: "/icons/icon-192.png", apple: "/icons/apple-touch-icon.png" },
};

// Phones: fill the screen edge to edge (the route page keeps clear of the notch with safe-area padding).
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#1f6feb" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body><Providers><AppShell>{children}</AppShell></Providers></body></html>;
}
