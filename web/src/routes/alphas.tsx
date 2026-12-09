import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Alphas } from "../pages/Alphas";
import { NewAlpha } from "../pages/NewAlpha";
import { Studio } from "../pages/Studio";

export const alphasRoutes: RouteObject[] = [
  { path: "/alphas", element: <Alphas />, handle: { section: "research", view: "alphas", label: "Alphas", order: 1 } satisfies ViewHandle },
  { path: "/alphas/new", element: <NewAlpha /> },
  { path: "/alphas/:name", element: <Studio /> },
];
