import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { Connectors } from "../pages/Connectors";
import { Trading } from "../pages/Trading";
import { TradingLogs } from "../pages/TradingLogs";
import { TradingOrders } from "../pages/TradingOrders";
import { TradingPositions } from "../pages/TradingPositions";

// Live trading, in the order of the table of Spec 16 section 13.1: Live, Accounts, Orders, Positions, then Logs; Paper and Alerts are in their own route files.
export const tradingRoutes: RouteObject[] = [
  { path: "/trading", element: <Trading />, handle: { section: "live", view: "live", label: "Live", order: 1 } satisfies ViewHandle },
  { path: "/connectors", element: <Connectors />, handle: { section: "live", view: "accounts", label: "Accounts", order: 2 } satisfies ViewHandle },
  { path: "/trading/orders", element: <TradingOrders />, handle: { section: "live", view: "orders", label: "Orders", order: 3 } satisfies ViewHandle },
  { path: "/trading/positions", element: <TradingPositions />, handle: { section: "live", view: "positions", label: "Positions", order: 4 } satisfies ViewHandle },
  { path: "/trading/logs", element: <TradingLogs />, handle: { section: "live", view: "logs", label: "Logs", order: 5 } satisfies ViewHandle },
];
