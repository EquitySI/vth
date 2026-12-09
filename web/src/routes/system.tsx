import type { RouteObject } from "react-router-dom";
import { Connections } from "../pages/Connections";
import { Plugins } from "../pages/Plugins";
import { Setup } from "../pages/Setup";
import { Tutorial } from "../pages/Tutorial";

export const systemRoutes: RouteObject[] = [
  { path: "/plugins", element: <Plugins /> },
  { path: "/connections", element: <Connections /> },
  { path: "/tutorial", element: <Tutorial /> },
  { path: "/setup", element: <Setup /> },
];
