import type { NextConfig } from "next";

const demo = process.env.NEXT_PUBLIC_CIVIX_DATA_MODE === "demo";

// These pages only ever had simulated numbers (the real incident and observation APIs need a
// municipal sign-in that this website does not have). In live mode they are not shown at all.
const demoOnlyPages = ["/map", "/incidents", "/incidents/:id", "/analytics", "/traffic", "/weather", "/hazards", "/hydrology", "/infrastructure", "/observations", "/data-sources", "/system-health", "/settings"];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  devIndicators: false,
  // Lets a second dev server run beside another one (set CIVIX_DIST_DIR=.next-alt).
  distDir: process.env.CIVIX_DIST_DIR || ".next",
  async redirects() {
    if (demo) return [];
    return [{ source: "/", destination: "/route", permanent: false }, ...demoOnlyPages.map((source) => ({ source, destination: "/route", permanent: false }))];
  },
};

export default nextConfig;
