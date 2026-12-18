import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Strategies } from "../pages/Strategies";
import { StrategyBuilder } from "../pages/StrategyBuilder";
import { StrategyDetail } from "../pages/StrategyDetail";
import { StrategyMethod } from "../pages/StrategyMethod";

// Strategies is the fifth view of Research (Summary, Alphas, Runs, Optimize, Strategies, Datasets, Profiles).
// The builder and a strategy's detail open from the list and carry no `handle`: the current view is the route with
// the longest matching prefix. A fixed address comes before the one with a parameter, so "new" and "method" are not a strategy's name.
export const strategiesRoutes: RouteObject[] = [
  { path: "/research/strategies", element: <Strategies />, handle: { section: "research", view: "strategies", label: "Strategies", order: 5 } satisfies ViewHandle },
  { path: "/research/strategies/new", element: <StrategyBuilder /> },
  { path: "/research/strategies/method", element: <StrategyMethod /> },
  { path: "/research/strategies/:name", element: <StrategyDetail /> },
];
