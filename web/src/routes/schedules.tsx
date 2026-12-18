import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { ScheduleRuns } from "../pages/ScheduleRuns";
import { Schedules } from "../pages/Schedules";

// The schedules are the second tab of Agents; their runs are a page of that tab.
export const schedulesRoutes: RouteObject[] = [
  { path: "/agents/schedules", element: <Schedules />, handle: { section: "agents", view: "schedules", label: "Schedules", order: 2 } satisfies ViewHandle },
  { path: "/agents/schedules/runs", element: <ScheduleRuns /> },
];
