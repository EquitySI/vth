import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { ScheduleRuns } from "../pages/ScheduleRuns";
import { Schedules } from "../pages/Schedules";

// Schedules is its own place in the left bar (UX11-16): the schedules of every agent, and what ran, as its two tabs.
export const schedulesRoutes: RouteObject[] = [
  { path: "/schedules", element: <Schedules />, handle: { section: "schedules", view: "schedules", label: "Schedules", order: 1 } satisfies ViewHandle },
  { path: "/schedules/runs", element: <ScheduleRuns />, handle: { section: "schedules", view: "runs", label: "Runs", order: 2 } satisfies ViewHandle },
];
