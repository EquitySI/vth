import type { RouteObject } from "react-router-dom";
import { Schedules } from "../pages/Schedules";

export const schedulesRoutes: RouteObject[] = [{ path: "/bots/schedules", element: <Schedules /> }];
