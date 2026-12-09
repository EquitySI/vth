import type { RouteObject } from "react-router-dom";
import { DatasetView } from "../pages/DatasetView";
import { Datasets } from "../pages/Datasets";
import { Download } from "../pages/Download";
import { Ohlcv } from "../pages/Ohlcv";

export const datasetsRoutes: RouteObject[] = [
  { path: "/ohlcv", element: <Ohlcv /> },
  { path: "/datasets", element: <Datasets /> },
  { path: "/datasets/download", element: <Download /> },
  { path: "/datasets/:id", element: <DatasetView /> },
];
