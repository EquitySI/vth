import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Overview } from "../pages/Overview";

export const homeRoutes: RouteObject[] = [
  { path: "/", element: <Overview />, handle: { section: "home", view: "overview", label: "Overview", order: 1 } satisfies ViewHandle },
];
