import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Profiles } from "../pages/Profiles";

export const profilesRoutes: RouteObject[] = [
  { path: "/research/profiles", element: <Profiles />, handle: { section: "research", view: "profiles", label: "Profiles", order: 7 } satisfies ViewHandle },
];
