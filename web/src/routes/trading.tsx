import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Connectors } from "../pages/Connectors";

// Live trading: the account center today; the Live, Orders, Positions and Logs views join it here.
export const tradingRoutes: RouteObject[] = [
  { path: "/connectors", element: <Connectors />, handle: { section: "live", view: "accounts", label: "Accounts", order: 2 } satisfies ViewHandle },
];
