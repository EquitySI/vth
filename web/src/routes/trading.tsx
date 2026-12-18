import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Connections } from "../pages/Connections";
import { Connectors } from "../pages/Connectors";
import { Trading } from "../pages/Trading";
import { TradingLogs } from "../pages/TradingLogs";
import { TradingOrders } from "../pages/TradingOrders";
import { TradingPositions } from "../pages/TradingPositions";

// Live, in the order of its tabs: Summary, Accounts, Connectors, Orders, Positions, Logs; Alerts is in its own route file.
// Connectors shows the connections the PC exports (`?view=export`) until the venues list lands there.
export const tradingRoutes: RouteObject[] = [
  { path: "/live", element: <Trading />, handle: { section: "live", view: "live", label: "Summary", order: 1 } satisfies ViewHandle },
  { path: "/live/accounts", element: <Connectors />, handle: { section: "live", view: "accounts", label: "Accounts", order: 2 } satisfies ViewHandle },
  { path: "/live/connectors", element: <Connections />, handle: { section: "live", view: "connectors", label: "Connectors", order: 3 } satisfies ViewHandle },
  { path: "/trading/orders", element: <TradingOrders />, handle: { section: "live", view: "orders", label: "Orders", order: 4 } satisfies ViewHandle },
  { path: "/trading/positions", element: <TradingPositions />, handle: { section: "live", view: "positions", label: "Positions", order: 5 } satisfies ViewHandle },
  { path: "/trading/logs", element: <TradingLogs />, handle: { section: "live", view: "logs", label: "Logs", order: 6 } satisfies ViewHandle },
];
