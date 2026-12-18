import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Alerts } from "../pages/Alerts";

// Alerts is the last tab of Live: Summary, Accounts, Connectors, Orders, Positions, Logs, Alerts.
export const alertsRoutes: RouteObject[] = [
  { path: "/alerts", element: <Alerts />, handle: { section: "live", view: "alerts", label: "Alerts", order: 7 } satisfies ViewHandle },
];
