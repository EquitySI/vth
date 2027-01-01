import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { matchPath, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { keys as connectorKeys } from "../api/connectors";
import { cancelJob } from "../api/jobs";
import { announceHalted, onHaltedAnswer } from "../api/trading";
import { isDesktop } from "../api/desktop";
import type { AccountHead } from "../design/contract/connectors";
import type { PaletteAction } from "../design/contract/palette";
import { useViewportWidth } from "../design/primitives";
import { breakpoint } from "../design/tokens/tokens";
import { useDevicePrefs } from "../lib/appPrefsStore";
import { useThemePref } from "../lib/theme";
import { placeOf, sectionsOf } from "../screens/workspace/places";
import { nextTheme } from "../screens/workspace/theme";
import { withBusy } from "../screens/workspace/sidebar";
import { NowProvider } from "../screens/shared/clock";
import { PeriodControl } from "../screens/research-home/PeriodControl";
import { WorkspaceView } from "../screens/workspace/WorkspaceView";
import { AppShellView, connectionOf, type AppLink } from "../screens/app-shell/AppShellView";
import { appAddressOf } from "../screens/app-shell/places";
import { AppPrefsProvider } from "../screens/shared/appPrefs";
import { useMainLinkWatch } from "../screens/workspace/mainLink";
import { usePluginsAvailable } from "../plugins/available";
import { useJobRows, useRefreshWhenJobsFinish } from "./JobsTray";
import { HaltSheet } from "./halt/HaltSheet";
import { useAlertsBar } from "./alerts/useAlertsBar";
import { useBotDock } from "./dock/BotDock";
import { useDockState } from "./dock/useDockState";
import { usePageContext } from "./dock/usePageContext";
import { HaltAccountsContext } from "../screens/command-palette/haltAccounts";
import { PaletteHost } from "./workspace/PaletteHost";
import { LeftBarPlugins } from "./workspace/sidebarPlugins";
import { hasScreen, isPluginsPath, useRouteTable, withoutPlugins } from "./workspace/routeTable";
import { useShell } from "./workspace/useShell";
import { useShortcuts } from "./workspace/useShortcuts";
import { useMinuteClock, useSidebar } from "./workspace/useSidebar";
import { useWorkspace } from "./workspace/useWorkspace";

const STRATEGIES_PERIOD_NOTE = "Filters strategies by when a version was saved. The metrics are those of the newest version.";

/** Counts the moves through the history (Back and Forward) and the shell's own links: the view they show starts anew. */
function usePopped(): [number, () => void] {
  const [visit, setVisit] = useState(0);
  useEffect(() => {
    const moved = () => setVisit((count) => count + 1);
    window.addEventListener("popstate", moved);
    return () => window.removeEventListener("popstate", moved);
  }, []);
  return [visit, () => setVisit((count) => count + 1)];
}

/** The workspace (Spec 16 section 14): the sidebar with its five sections and the system menu, the top bar, one view
 * and the Agent Dock. The sidebar and the palette list the routes of the router that have a `handle` (section 13.1). */
function Workspace() {
  const routes = useRouteTable();
  // A phone and a tablet have no Plugins: the table they list and open from has none of its pages (`/plugins`, `/plugins/js/:name`).
  const pluginsShown = usePluginsAvailable();
  const table = useMemo(() => (pluginsShown ? routes : withoutPlugins(routes)), [routes, pluginsShown]);
  const location = useLocation();
  const navigate = useNavigate();
  const address = `${location.pathname}${location.search}`;
  const { shell, failures, bots, retry } = useShell();
  // The one watcher of the link to the main (UX11-25): the chip, the banner and the actions that need the main.
  const mainLink = useMainLinkWatch();
  const jobs = useJobRows();
  useRefreshWhenJobsFinish();
  const [sidebar, onSidebar] = useSidebar();
  const [dock, patchDock] = useDockState();
  const page = usePageContext();
  const [busyBot, setBusyBot] = useState<string | null>(null);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  // Maximized lasts until Restore, Escape or the dock closes.
  const [dockMaximized, setDockMaximized] = useState(false);
  // Halt from the top bar (Spec 16 section 18.19): the one sheet asks first; the answer tells the views that show the account.
  const qc = useQueryClient();
  const [haltAsking, setHaltAsking] = useState<string | null>(null);
  const [halted, setHalted] = useState<string | null>(null);
  // A halt answered anywhere (Live, Home, the palette, here) changes the shell's accounts: they are read again.
  const haltedHere = (head: AccountHead) => {
    announceHalted(head);
    setHalted(head.key);
  };
  useEffect(() => onHaltedAnswer(() => void qc.invalidateQueries({ queryKey: connectorKeys.accounts() })), [qc]);
  const [theme, setTheme] = useThemePref();
  const workspace = useWorkspace();
  const [visit, startAnew] = usePopped();
  const narrow = useViewportWidth() < breakpoint.window;
  const sections = useMemo(() => sectionsOf(table.views), [table]);
  const { section, view } = placeOf(sections, address);

  // The section the address moves into opens, if it was closed; a reload keeps what the person chose.
  const before = useRef(section);
  useEffect(() => {
    if (before.current !== section) {
      before.current = section;
      onSidebar({ type: "arrive", id: section });
    }
  }, [section, onSidebar]);

  const open = (to: string) => {
    setJobsOpen(false);
    startAnew();
    if (to !== address) {
      navigate(to);
    }
  };

  // The alerts bell and the browser's toasts (Spec 16 sections 14.1 and 18.34).
  const alerts = useAlertsBar(open);

  useShortcuts({
    palette: () => setPaletteOpen((was) => !was),
    jobs: () => setJobsOpen((was) => !was),
    sidebar: () => onSidebar({ type: "toggle", narrow }),
    dock: () => patchDock((state) => ({ open: !state.open })),
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) {
        onSidebar({ type: "close-over" });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onSidebar]);

  const act = (action: PaletteAction) => {
    if (action === "new_alpha") {
      open("/research/alphas/new");
    } else if (action === "pair_phone") {
      open("/devices");
    } else if (action === "toggle_theme") {
      setTheme(nextTheme(theme));
    } else if (action === "show_jobs") {
      setJobsOpen(true);
    } else if (action === "toggle_sidebar") {
      onSidebar({ type: "toggle", narrow });
    } else if (action === "toggle_dock") {
      patchDock((state) => ({ open: !state.open }));
    }
  };

  useEffect(() => {
    if (!dock.open) {
      setDockMaximized(false);
    }
  }, [dock.open]);
  const dockPanel = useBotDock({
    state: dock,
    patch: patchDock,
    page,
    onBusyChange: setBusyBot,
    maximized: dockMaximized && !narrow,
    onMaximize: narrow ? undefined : () => setDockMaximized((was) => !was),
  });

  const botsShown = bots.data ? { ...bots, data: withBusy(bots.data, busyBot ? [busyBot] : []) } : bots;
  return (
    <div className="flex h-full min-w-0">
      <div className="h-full min-w-0 flex-1">
        <WorkspaceView
          address={address}
          viewKey={`${location.pathname}@${visit}`}
          shell={shell}
          failures={failures}
          bots={botsShown}
          sections={sections}
          hasPage={(to) => hasScreen(table, to)}
          sidebar={sidebar}
          onSidebar={onSidebar}
          narrow={narrow}
          jobs={jobs}
          jobsOpen={jobsOpen}
          onJobsOpen={setJobsOpen}
          onCancelJob={cancelJob}
          // The top bar's places of the accounts that trade with their Halt, and of the alerts bell (Spec 16 section 14.1
          // item 2): each is filled by the package that builds it, here and nowhere else.
          onHaltAsk={setHaltAsking}
          halted={halted}
          onDismissHalted={() => setHalted(null)}
          topBarAlerts={alerts.bell}
          toasts={alerts.toasts}
          plugins={(link) => <LeftBarPlugins address={address} link={link} />}
          // The period of the Research views, at the end of their page's actions; Strategies says what it filters.
          periodPicker={<PeriodControl note={view === "strategies" ? STRATEGIES_PERIOD_NOTE : undefined} />}
          dock={location.pathname === "/setup" ? undefined : dockPanel}
          dockOpen={dock.open}
          dockWidth={dock.width}
          onDockWidth={(width) => patchDock({ width })}
          dockMaximized={dockMaximized && !narrow}
          onDockRestore={() => setDockMaximized(false)}
          dockBusy={busyBot !== null && !dock.open}
          onToggleDock={() => patchDock((state) => ({ open: !state.open }))}
          onBot={(id) => {
            // The dock follows the bot of the row, unless a turn of another bot runs in it.
            if (busyBot === null || busyBot === id) {
              patchDock({ open: true, bot: id });
            }
          }}
          onTheme={setTheme}
          onOpen={open}
          onPalette={() => setPaletteOpen(true)}
          onRetry={retry}
          node={mainLink.node}
          onLinkRetry={mainLink.retry}
          linkBack={mainLink.back}
          onLinkBackDismiss={mainLink.dismissBack}
          onLinkRefresh={() => {
            mainLink.dismissBack();
            void qc.invalidateQueries();
          }}
          // A laptop's browser pairs again on the main's sign-in page; the desktop app on Devices.
          onPairAgain={() => (isDesktop() ? open("/devices") : window.location.reload())}
          onUpdateApp={() => open("/settings")}
        >
          {/* The page is the window's main landmark; the box itself adds nothing to the layout. */}
          <main className="contents">
            {!pluginsShown && isPluginsPath(location.pathname) ? <Navigate to="/" replace /> : <Outlet />}
          </main>
        </WorkspaceView>
      </div>
      {paletteOpen ? (
        <HaltAccountsContext.Provider value={{ accounts: shell.data?.accounts ?? [], onHalted: haltedHere }}>
          <PaletteHost
            table={table}
            accounts={shell.data?.accounts ?? []}
            recent={workspace.recent}
            onUse={workspace.use}
            onOpen={open}
            onAction={act}
            onClose={() => setPaletteOpen(false)}
          />
        </HaltAccountsContext.Provider>
      ) : null}
      {haltAsking ? (
        <HaltSheet
          account={haltAsking}
          environment={shell.data?.accounts.find((account) => account.key === haltAsking)?.environment}
          onDone={(answer) => {
            setHaltAsking(null);
            if (answer) {
              haltedHere(answer);
            }
          }}
        />
      ) : null}
    </div>
  );
}

function subscribeOnline(listener: () => void): () => void {
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

/** Whether the browser has a network; a browser that cannot tell is online. */
function useOnline(): boolean {
  return useSyncExternalStore(subscribeOnline, () => navigator.onLine !== false);
}

/** The app below 1 024 px (UX-12): Chat, Agents and Settings in the person's own order, in a tab bar or a side rail, and the
 * connection to the PC as a banner and the line under a large title. Any other address is replaced by Chat in the
 * history, so Back does not return to it. */
function AppWorkspace() {
  const location = useLocation();
  const navigate = useNavigate();
  const address = `${location.pathname}${location.search}`;
  const { shell, failures, retry } = useShell();
  const prefs = useDevicePrefs();
  const online = useOnline();
  const clock = useMinuteClock();
  // When the server stopped answering: "Reconnecting" for a while, then "Cannot reach" with Retry.
  const down = failures.server !== undefined;
  const [downSince, setDownSince] = useState<number | null>(null);
  useEffect(() => {
    setDownSince((was) => (down ? (was ?? Date.now()) : null));
  }, [down]);
  const [, tick] = useState(0);
  useEffect(() => {
    if (downSince === null) {
      return undefined;
    }
    const timer = setTimeout(() => tick((count) => count + 1), 30_000);
    return () => clearTimeout(timer);
  }, [downSince]);
  const connection = connectionOf({ online, checking: shell.status === "loading" && shell.data === null, downSince, now: Date.now() });
  const lands = appAddressOf(address);
  if (lands !== address) {
    return <Navigate to={lands} replace />;
  }
  const link: AppLink = {
    connection,
    serverName: shell.data?.server_name ?? window.location.hostname,
    host: window.location.host,
    version: shell.data?.server.version ?? null,
    onRetry: retry,
  };
  return (
    <NowProvider now={clock}>
      <AppPrefsProvider value={prefs}>
        <AppShellView
          address={address}
          onOpen={(to) => (to === address ? undefined : navigate(to))}
          connection={connection}
          serverName={link.serverName}
          host={link.host}
          onRetry={retry}
        >
          <Outlet context={link} />
        </AppShellView>
      </AppPrefsProvider>
    </NowProvider>
  );
}

/** From the desktop width (1 024 px) up the PC workspace; below it the app. Two pages stand alone, with no sidebar, bar or
 * dock around them: Setup, the desktop app's first page, which runs before the CLI is ready; and the first-run welcome,
 * from the desktop width up (FINAL-77). */
export function Layout() {
  const location = useLocation();
  const clock = useMinuteClock();
  const app = useViewportWidth() < breakpoint.desktop;
  const alone = (location.pathname === "/setup" && isDesktop()) || (!app && matchPath("/welcome", location.pathname) !== null);
  if (alone) {
    return (
      <main className="h-full overflow-auto">
        <Outlet />
      </main>
    );
  }
  if (app) {
    return <AppWorkspace />;
  }
  // The sidebar's ages and the schedules' countdowns are measured against this clock; without one they read the epoch.
  return (
    <NowProvider now={clock}>
      <Workspace />
    </NowProvider>
  );
}

export function Page({ title, actions, children, sub }: { title: string; actions?: React.ReactNode; children: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-4 px-6 pb-16 pt-5">
      <div className="pagehead flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1>{title}</h1>
          {sub && <p className="mt-0.5 text-muted">{sub}</p>}
        </div>
        <div className="flex flex-wrap gap-2">{actions}</div>
      </div>
      {children}
    </div>
  );
}
