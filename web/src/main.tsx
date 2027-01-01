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
import "@fontsource-variable/inter/wght.css";
import interLicence from "@fontsource-variable/inter/LICENSE?raw";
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

// The font of the app is Inter, SIL Open Font License 1.1, and the licence goes with it: the built app holds its text,
// and the page's head names it. A file of its own would be named with a dot at its end, which Windows drops.
const licence = document.createElement("link");
licence.rel = "license";
licence.href = `data:text/plain;charset=utf-8,${encodeURIComponent(interLicence)}`;
document.head.append(licence);

// A letter of each part of the font that Vietnamese is written with (latin, latin-ext, vietnamese). A font that does not
// come within a second never holds the page back: the next family of `--font-family-sans` shows until it does.
const fontReady = () =>
  Promise.race([document.fonts.load('1em "Inter Variable"', "aăạ"), new Promise((done) => setTimeout(done, 1000))]).catch(() => undefined);

// The built page's stylesheet does not hold back the first paint: `index.html` draws its own placeholder, and the app
// draws once the stylesheet has loaded (src/boot.ts) and the font with it, so that no line wraps again a moment later.
void Promise.all([desktopStart(), stylesheetReady().then(fontReady)]).then(() =>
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
