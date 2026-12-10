import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Alerts } from "../pages/Alerts";

// Alerts (S-37) is the last view of Live trading in the table of Spec 16 section 13.1: Live, Accounts, Orders, Positions,
// Logs, Paper, Alerts.
export const alertsRoutes: RouteObject[] = [
  { path: "/alerts", element: <Alerts />, handle: { section: "live", view: "alerts", label: "Alerts", order: 7 } satisfies ViewHandle },
];
