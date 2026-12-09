import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Paper } from "../pages/Paper";

export const paperRoutes: RouteObject[] = [
  { path: "/paper", element: <Paper />, handle: { section: "live", view: "paper", label: "Paper", order: 6 } satisfies ViewHandle },
];
