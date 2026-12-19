import { RideAppLoader } from "@/features/ride/ride-app-loader";
import { RouteWorkspace } from "@/features/routing/route-workspace";
import { routePageIsDemo } from "@/lib/api/routing";

export default function RoutePage() {
  return routePageIsDemo() ? <RouteWorkspace /> : <RideAppLoader />;
}
