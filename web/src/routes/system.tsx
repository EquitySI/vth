import { Navigate, type RouteObject } from "react-router-dom";
import { Connections } from "../pages/Connections";
import { Devices } from "../pages/Devices";
import { Plugins } from "../pages/Plugins";
import { JsPluginPage, JsPluginRedirect } from "../plugins/JsPluginPage";
import { Settings } from "../pages/Settings";
import { Setup } from "../pages/Setup";
import { Tutorial } from "../pages/Tutorial";

// The system menu's pages carry no `handle`: the sidebar lists the five sections of Spec 16 section 13.1 and these
// are in the menu, which finds them by their address.
export const systemRoutes: RouteObject[] = [
  { path: "/settings", element: <Settings /> },
  { path: "/devices", element: <Devices /> },
  // The pair page of a phone's link, in normal mode (Spec 30 section 12.6).
  { path: "/pair", element: <Navigate to="/devices" replace /> },
  // `/plugins/<owner>/<name>`: one installed JS plugin in its own tab; its address and query are the view (Spec 41
  // section 8.5, CCR-41-6). The address before the owner, `/plugins/js/<name>`, replaces itself with the new one.
  {
    path: "/plugins",
    element: <Plugins />,
    children: [
      { path: ":owner/:name", element: <JsPluginPage /> },
      { path: "js/:name", element: <JsPluginRedirect /> },
    ],
  },
  { path: "/connections", element: <Connections /> },
  { path: "/tutorial", element: <Tutorial /> },
  { path: "/setup", element: <Setup /> },
];
