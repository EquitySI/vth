import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Alphas } from "../pages/Alphas";
import { NewAlpha } from "../pages/NewAlpha";
import { AlphaPageRoute } from "../screens/alpha-detail/AlphaPageRoute";

export const alphasRoutes: RouteObject[] = [
  { path: "/research/alphas", element: <Alphas />, handle: { section: "research", view: "alphas", label: "Alphas", order: 2 } satisfies ViewHandle },
  { path: "/research/alphas/new", element: <NewAlpha /> },
  { path: "/research/alphas/:name", element: <AlphaPageRoute /> },
];
