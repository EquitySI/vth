import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Alphas } from "./pages/Alphas";
import { DatasetView } from "./pages/DatasetView";
import { Datasets } from "./pages/Datasets";
import { Download } from "./pages/Download";
import { NewAlpha } from "./pages/NewAlpha";
import { Ohlcv } from "./pages/Ohlcv";
import { Optimize } from "./pages/Optimize";
import { Overview } from "./pages/Overview";
import { Profiles } from "./pages/Profiles";
import { RunDetail } from "./pages/RunDetail";
import { Runs } from "./pages/Runs";
import { Studio } from "./pages/Studio";
import "./styles.css";

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 5000, retry: 1, refetchOnWindowFocus: false } },
});

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <Overview /> },
      { path: "/alphas", element: <Alphas /> },
      { path: "/alphas/new", element: <NewAlpha /> },
      { path: "/alphas/:name", element: <Studio /> },
      { path: "/optimize", element: <Optimize /> },
      { path: "/optimize/:id", element: <Optimize /> },
      { path: "/runs", element: <Runs /> },
      { path: "/runs/:id", element: <RunDetail /> },
      { path: "/ohlcv", element: <Ohlcv /> },
      { path: "/datasets", element: <Datasets /> },
      { path: "/datasets/download", element: <Download /> },
      { path: "/datasets/:id", element: <DatasetView /> },
      { path: "/profiles", element: <Profiles /> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>,
);
