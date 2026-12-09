import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Schedules } from "../pages/Schedules";

export const schedulesRoutes: RouteObject[] = [
  { path: "/bots/schedules", element: <Schedules />, handle: { section: "schedules", view: "schedules", label: "Schedules", order: 1 } satisfies ViewHandle },
];
