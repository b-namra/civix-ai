import { LiveRouteWorkspace } from "@/features/routing/live-route-workspace";
import { RouteWorkspace } from "@/features/routing/route-workspace";
import { routePageIsDemo } from "@/lib/api/routing";

export default function RoutePage() {
  return routePageIsDemo() ? <RouteWorkspace /> : <LiveRouteWorkspace />;
}
