import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Strategies } from "../pages/Strategies";
import { StrategyBuilder } from "../pages/StrategyBuilder";
import { StrategyDetail } from "../pages/StrategyDetail";

// Strategies is the second view of Research (Spec 16 section 13.1: Alphas, Strategies, Runs, Optimize, Data, Profiles).
// The builder and a strategy's detail open from the list and carry no `handle`: the current view is the route with
// the longest matching prefix. A fixed address comes before the one with a parameter, so "new" is not a strategy's name.
export const strategiesRoutes: RouteObject[] = [
  { path: "/strategies", element: <Strategies />, handle: { section: "research", view: "strategies", label: "Strategies", order: 2 } satisfies ViewHandle },
  { path: "/strategies/new", element: <StrategyBuilder /> },
  { path: "/strategies/:name", element: <StrategyDetail /> },
];
