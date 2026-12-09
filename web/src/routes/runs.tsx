import type { RouteObject } from "react-router-dom";
import { Optimize } from "../pages/Optimize";
import { RunDetail } from "../pages/RunDetail";
import { Runs } from "../pages/Runs";

export const runsRoutes: RouteObject[] = [
  { path: "/optimize", element: <Optimize /> },
  { path: "/optimize/:id", element: <Optimize /> },
  { path: "/runs", element: <Runs /> },
  { path: "/runs/:id", element: <RunDetail /> },
];
