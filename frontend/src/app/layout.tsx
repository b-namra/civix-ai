import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Providers } from "@/app/providers";
import { AppShell } from "@/components/shell/app-shell";
import { THEME_BOOT_SCRIPT } from "@/features/map/theme";
import { IS_DEMO } from "@/lib/mode";

export const metadata: Metadata = {
  title: IS_DEMO ? "Civix · Demo command centre" : "Civix · Live roads for Kathmandu Valley",
  description: IS_DEMO ? "Simulated municipal command centre (demo mode)" : "Plan a trip on the Kathmandu Valley road network with official road updates and live rerouting",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "Civix", statusBarStyle: "default" },
  icons: { icon: "/icons/icon-192.png", apple: "/icons/apple-touch-icon.png" },
};

// Phones: fill the screen edge to edge (the route page keeps clear of the notch with safe-area padding).
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#1f6feb" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" suppressHydrationWarning><head><script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} /></head><body><Providers><AppShell>{children}</AppShell></Providers></body></html>;
}
