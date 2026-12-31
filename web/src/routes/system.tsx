import { Navigate, type RouteObject } from "react-router-dom";
import { Devices } from "../pages/Devices";
import { Marketplace, PluginPage, Plugins } from "../pages/Plugins";
import { JsPluginRedirect } from "../plugins/JsPluginPage";
import { Settings } from "../pages/Settings";
import { Setup } from "../pages/Setup";
import { Tutorial } from "../pages/Tutorial";
import { AddWorkerPage, JobPage, JobsPage, WorkerPage, WorkersPage } from "../pages/Workers";
import { SETTINGS_PAGE_IDS } from "../screens/app-settings/pages";
import { WelcomePage } from "../screens/generate-examples/WelcomePage";
import { Renamed } from "./redirects";

// The system menu's pages carry no `handle`: the left bar lists Home, Research, Live and Agents, and these are in the
// menu, which finds them by their address.
export const systemRoutes: RouteObject[] = [
  // `?tab=` opens a part of Settings; the old `?section=` replaces itself with it.
  // Its pages (`/settings/tabs`) are the app's below 1 024 px; the page of Settings draws the open one itself.
  { path: "/settings", element: <Renamed page={<Settings />} />, children: SETTINGS_PAGE_IDS.map((path) => ({ path, element: null })) },
  { path: "/devices", element: <Devices /> },
  // The pair page of a phone's link, in normal mode (Spec 30 section 12.6).
  { path: "/pair", element: <Navigate to="/devices" replace /> },
  // `/plugins`: the JS plugins of this PC; `/plugins/marketplace`: every entry of the catalog (UX-07e). `/plugins/<owner>/<name>`:
  // one installed JS plugin in its own tab; its address and query are the view (Spec 41 section 8.5, CCR-41-6), or the
  // detail of a plugin of another kind, such as the one a dataset came from. The address before the owner, `/plugins/js/<name>`, replaces itself with the new one.
  {
    path: "/plugins",
    element: <Plugins />,
    children: [
      { path: "marketplace", element: <Marketplace /> },
      { path: ":owner/:name", element: <PluginPage /> },
      { path: "js/:name", element: <JsPluginRedirect /> },
    ],
  },
  // The first run of an empty home: Home sends it here once.
  { path: "/welcome", element: <WelcomePage /> },
  { path: "/tutorial", element: <Tutorial /> },
  { path: "/setup", element: <Setup /> },
  // The main's workers and the jobs it placed (DIST-06): `/workers/add` before `/workers/:id`.
  { path: "/workers", element: <WorkersPage /> },
  { path: "/workers/add", element: <AddWorkerPage /> },
  { path: "/workers/:id", element: <WorkerPage /> },
  { path: "/jobs", element: <JobsPage /> },
  { path: "/jobs/:id", element: <JobPage /> },
];
