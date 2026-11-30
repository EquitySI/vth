import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { appStatus, isDesktop } from "./api/desktop";
import { Layout } from "./components/Layout";
import { I18nProvider } from "./lib/i18n";
import { Alphas } from "./pages/Alphas";
import { Bots } from "./pages/Bots";
import { BotWorkspace } from "./pages/BotWorkspace";
import { Chat } from "./pages/Chat";
import { Connections } from "./pages/Connections";
import { Connectors } from "./pages/Connectors";
import { DatasetView } from "./pages/DatasetView";
import { Datasets } from "./pages/Datasets";
import { Download } from "./pages/Download";
import { NewAlpha } from "./pages/NewAlpha";
import { Ohlcv } from "./pages/Ohlcv";
import { Optimize } from "./pages/Optimize";
import { Paper } from "./pages/Paper";
import { Plugins } from "./pages/Plugins";
import { Overview } from "./pages/Overview";
import { Profiles } from "./pages/Profiles";
import { RunDetail } from "./pages/RunDetail";
import { Runs } from "./pages/Runs";
import { Schedules } from "./pages/Schedules";
import { Setup } from "./pages/Setup";
import { Studio } from "./pages/Studio";
import { Tutorial } from "./pages/Tutorial";
import "./styles.css";

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 5000, retry: 1, refetchOnWindowFocus: false } },
});

// In the desktop app a missing vth sends the first page to Setup.
const desktopStart = async () => {
  if (!isDesktop()) return;
  try {
    if (!(await appStatus()).cli && window.location.pathname !== "/setup") window.history.replaceState(null, "", "/setup");
  } catch {
    /* the Setup page shows the problem */
  }
};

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
      { path: "/paper", element: <Paper /> },
      { path: "/connectors", element: <Connectors /> },
      { path: "/plugins", element: <Plugins /> },
      { path: "/connections", element: <Connections /> },
      { path: "/runs", element: <Runs /> },
      { path: "/runs/:id", element: <RunDetail /> },
      { path: "/ohlcv", element: <Ohlcv /> },
      { path: "/datasets", element: <Datasets /> },
      { path: "/datasets/download", element: <Download /> },
      { path: "/datasets/:id", element: <DatasetView /> },
      { path: "/profiles", element: <Profiles /> },
      { path: "/bots", element: <Bots /> },
      { path: "/bots/schedules", element: <Schedules /> },
      { path: "/bots/:id", element: <BotWorkspace /> },
      { path: "/chat", element: <Chat /> },
      { path: "/tutorial", element: <Tutorial /> },
      { path: "/setup", element: <Setup /> },
    ],
  },
]);

void desktopStart().then(() =>
  createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <I18nProvider>
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </I18nProvider>
  </React.StrictMode>,
),
);
