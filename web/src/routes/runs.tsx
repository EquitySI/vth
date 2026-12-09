import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Optimize } from "../pages/Optimize";
import { RunDetail } from "../pages/RunDetail";
import { Runs } from "../pages/Runs";

export const runsRoutes: RouteObject[] = [
  { path: "/optimize", element: <Optimize />, handle: { section: "research", view: "optimize", label: "Optimize", order: 4 } satisfies ViewHandle },
  { path: "/optimize/:id", element: <Optimize /> },
  { path: "/runs", element: <Runs />, handle: { section: "research", view: "runs", label: "Runs", order: 3 } satisfies ViewHandle },
  { path: "/runs/:id", element: <RunDetail /> },
];
