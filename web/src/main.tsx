import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { appStatus, isDesktop } from "./api/desktop";
import { stylesheetReady } from "./boot";
import { I18nBridge } from "./i18n";
import { I18nProvider } from "./lib/i18n";
import { appRoutes } from "./routes";
import { withNotFound } from "./screens/not-found/routes";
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

const router = createBrowserRouter(withNotFound(appRoutes));

// The built page's stylesheet does not hold back the first paint: `index.html` draws its own placeholder, and the app
// draws once the stylesheet has loaded (src/boot.ts).
void Promise.all([desktopStart(), stylesheetReady()]).then(() =>
  createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={client}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>
  </React.StrictMode>,
),
);
