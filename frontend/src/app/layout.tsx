import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Inter, Inter_Tight, Mukta } from "next/font/google";
import { Providers } from "@/app/providers";
import { THEME_HEAD_SCRIPT } from "@/lib/theme";

// Self-hosted by Next.js at build time: no request goes to Google when the page is used.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const interTight = Inter_Tight({ subsets: ["latin"], variable: "--font-inter-tight", display: "swap" });
const mukta = Mukta({ subsets: ["devanagari", "latin"], weight: ["400", "500", "600", "700", "800"], variable: "--font-mukta", display: "swap" });

export const metadata: Metadata = {
  title: "Civix · Kathmandu Valley roads and reports",
  description: "Road status, route planning and problem reports for the Kathmandu Valley",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "Civix", statusBarStyle: "default" },
  icons: { icon: "/icons/icon-192.png", apple: "/icons/apple-touch-icon.png" },
};

// Phones: fill the screen edge to edge (the route page keeps clear of the notch with safe-area padding).
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#1f6feb" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en" suppressHydrationWarning className={`${inter.variable} ${interTight.variable} ${mukta.variable}`}>
    <head><script dangerouslySetInnerHTML={{ __html: THEME_HEAD_SCRIPT }} /></head>
    <body><Providers>{children}</Providers></body>
  </html>;
}
