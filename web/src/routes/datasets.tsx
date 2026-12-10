import { Navigate, type RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { DatasetView } from "../pages/DatasetView";
import { Datasets } from "../pages/Datasets";
import { Download } from "../pages/Download";
import { SymbolList } from "../pages/SymbolList";

// The dataset addresses (Spec 16 section 13.2): the list, the download form of a venue that is no broker market, and one
// dataset. `/ohlcv`, the OHLCV store's address, redirects to the downloaded datasets (D-122).
export const datasetsRoutes: RouteObject[] = [
  { path: "/ohlcv", element: <Navigate to="/datasets?state=downloaded" replace /> },
  { path: "/datasets", element: <Datasets />, handle: { section: "research", view: "data", label: "Data", order: 5 } satisfies ViewHandle },
  { path: "/datasets/download", element: <Download /> },
  { path: "/datasets/lists/:market", element: <SymbolList /> },
  { path: "/datasets/:id", element: <DatasetView /> },
];
