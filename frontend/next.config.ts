import type { NextConfig } from "next";

/** Staff pages used to live at the top level. The old URLs still work and send people to /staff. */
const MOVED: Array<[string, string]> = [
  ["/command", "/staff"],
  ["/incidents", "/staff/incidents"],
  ["/incidents/:id", "/staff/incidents/:id"],
  ["/map", "/staff/map"],
  ["/official", "/staff/roads"],
  ["/analytics", "/staff/analytics"],
  ["/hazards", "/staff/hazards"],
  ["/hydrology", "/staff/hydrology"],
  ["/infrastructure", "/staff/infrastructure"],
  ["/observations", "/staff/observations"],
  ["/traffic", "/staff/traffic"],
  ["/weather", "/staff/weather"],
  ["/data-sources", "/staff/admin/data-sources"],
  ["/settings", "/staff/admin/settings"],
  ["/system-health", "/staff/admin/system-health"],
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async redirects() {
    return MOVED.map(([source, destination]) => ({ source, destination, permanent: false }));
  },
};

export default nextConfig;
