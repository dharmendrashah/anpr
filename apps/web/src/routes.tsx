import type { ReactNode } from "react";
import { Camera, Cpu, Images, LayoutDashboard, PackageCheck, RadioTower, RefreshCw, Star, type LucideIcon } from "lucide-react";
import { Navigate, matchPath, useLocation, useNavigate, useParams } from "react-router";
import { CameraPage } from "./pages/CameraPage";
import { Cameras } from "./pages/Cameras";
import { CaptureAnalytics } from "./pages/CaptureAnalytics";
import { Check } from "./pages/Check";
import { CheckRun } from "./pages/CheckRun";
import { Fleet } from "./pages/Fleet";
import { GateDetail } from "./pages/GateDetail";
import { Golden } from "./pages/Golden";
import { NewGate } from "./pages/NewGate";
import { ModelPage } from "./pages/ModelPage";
import { Overview } from "./pages/Overview";
import { ReleasePage } from "./pages/ReleasePage";
import { Releases } from "./pages/Releases";
import { Software } from "./pages/Software";
import { Training } from "./pages/Training";
import { CaptureVideo, Watch } from "./pages/Watch";
import { checkLink, type Side } from "./lib/check";

/**
 * Every page of the dashboard, in one place.
 *
 * To add a page: add an entry here. `path` may hold path parameters (`/things/:thingId`, optional
 * ones as `:tab?`); the page reads them with `useParams`, and keeps its filters in the address bar
 * with `useQueryState` (see lib/urlState.ts). Give it `nav` to show it in the sidebar. Nothing else
 * needs to change: the router, the page title and the sidebar are all built from this list.
 */
export interface AppRoute {
  path: string;
  title: string;
  element: ReactNode;
  nav?: { label: string; to: string; icon: LucideIcon; group: "Work" | "Models" };
}

function OverviewPage() {
  const navigate = useNavigate();
  return <Overview onGoToReview={() => navigate(checkLink("pictures", { queue: "needs_plate" }))} />;
}

/** An old address of a list or a capture: the same parameters, on the Check page. */
function ToCheck({ side }: { side: Side }) {
  const { eventId } = useParams();
  const { search } = useLocation();
  const params = new URLSearchParams({ side });
  for (const [key, value] of new URLSearchParams(search)) if (key !== "side") params.set(key, value);
  if (eventId !== undefined) params.set("open", eventId);
  return <Navigate to={`/check?${params}`} replace />;
}

export const ROUTES: AppRoute[] = [
  { path: "/overview", title: "Overview", element: <OverviewPage />, nav: { label: "Overview", to: "/overview", icon: LayoutDashboard, group: "Work" } },
  { path: "/check", title: "Check", element: <Check />, nav: { label: "Check", to: "/check", icon: Images, group: "Work" } },
  { path: "/check/run", title: "Check", element: <CheckRun /> },
  { path: "/captures", title: "Check", element: <ToCheck side="gate" /> },
  { path: "/captures/analytics", title: "Capture analytics", element: <CaptureAnalytics /> },
  { path: "/captures/:eventId", title: "Check", element: <ToCheck side="gate" /> },
  { path: "/captures/:eventId/video", title: "Capture video", element: <CaptureVideo /> },
  { path: "/watch/:gate/:camera", title: "Watch video", element: <Watch /> },
  { path: "/gates", title: "Gates", element: <Fleet />, nav: { label: "Gates", to: "/gates", icon: RadioTower, group: "Work" } },
  { path: "/gates/new", title: "Add a gate", element: <NewGate /> },
  { path: "/gates/:gateId/:tab?", title: "Gate", element: <GateDetail /> },
  { path: "/software", title: "Software", element: <Software />, nav: { label: "Software", to: "/software", icon: RefreshCw, group: "Work" } },
  { path: "/cameras", title: "Cameras", element: <Cameras />, nav: { label: "Cameras", to: "/cameras", icon: Camera, group: "Work" } },
  { path: "/cameras/:gateId/:cameraId", title: "Camera", element: <CameraPage /> },
  { path: "/review", title: "Check", element: <ToCheck side="pictures" /> },
  { path: "/training", title: "Models", element: <Training />, nav: { label: "Models", to: "/training", icon: Cpu, group: "Models" } },
  { path: "/training/:task", title: "Model", element: <ModelPage /> },
  { path: "/golden", title: "Golden set", element: <Golden />, nav: { label: "Golden set", to: "/golden", icon: Star, group: "Models" } },
  { path: "/releases/:version", title: "Releases", element: <ReleasePage /> },
  { path: "/releases", title: "Releases", element: <Releases />, nav: { label: "Releases", to: "/releases", icon: PackageCheck, group: "Models" } },
];

export function titleFor(pathname: string): string {
  return ROUTES.find((route) => matchPath({ path: route.path, end: true }, pathname))?.title ?? "Not found";
}

// pages below another one's sidebar item that live at their own address
const ALSO_UNDER: Record<string, string> = { "/captures": "/check" };

export function isActive(to: string, pathname: string): boolean {
  const own = (base: string) => pathname === base || pathname.startsWith(`${base}/`);
  return own(to) || Object.entries(ALSO_UNDER).some(([base, item]) => item === to && own(base));
}
