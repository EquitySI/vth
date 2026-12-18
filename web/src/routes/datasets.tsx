import type { RouteObject } from "react-router-dom";
import type { ViewHandle } from "../components/workspace/routeTable";
import { DatasetView } from "../pages/DatasetView";
import { Datasets } from "../pages/Datasets";
import { Download } from "../pages/Download";
import { SymbolList } from "../pages/SymbolList";

// The dataset addresses (Spec 16 section 13.2): the list, the download form of a venue that is no broker market, a
// market's symbol list and one dataset. `/ohlcv`, the OHLCV store's address, is one of the old addresses (redirects.tsx).
export const datasetsRoutes: RouteObject[] = [
  { path: "/research/datasets", element: <Datasets />, handle: { section: "research", view: "datasets", label: "Datasets", order: 6 } satisfies ViewHandle },
  { path: "/research/datasets/download", element: <Download /> },
  { path: "/research/datasets/lists/:market", element: <SymbolList /> },
  { path: "/research/datasets/:id", element: <DatasetView /> },
];
