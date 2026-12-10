import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "expo-router";
import { createHomeApi } from "../../api/home";
import { useConnection } from "../../connection/provider";
import type { ConnectionState } from "../../connection/machine";
import { useAlertCounts } from "../../features/alerts/AlertCountsProvider";
import type { ShellView } from "../../design/contract/workspace";
import { UpdatingMark } from "../../design/primitives";
import { useChatPanel } from "../dock/useChatPanel";
import { NowProvider } from "../shared/clock";
import { useTheme, type ThemeMode } from "../../theme/ThemeProvider";
import { AppShellView, type Connection, type ShellAlerts } from "./AppShellView";
import { TAB_OPEN, designAddressOf, routeOfAddress } from "./routes";
import { useUpdateNotice } from "./updateNotice";
import type { ThemeChoice } from "../workspace/systemMenu";

// The app's shell (S-02) wired to the app: the open route, the paired PC, the one poll of the alerts, the theme and
// what a check of the update found. The design's AppShellView draws it.

/** The routes whose page draws the tab's views under its own large title. The tabs that list the screens of today do;
 * a page of today does not, so the shell keeps its row at the top for it. A tab that ports its views adds its route. */
const VIEWS_UNDER_TITLE: ReadonlySet<string> = new Set(["/research", "/live", "/bots", "/chat"]);

const CONNECTION: Record<ConnectionState, Connection> = {
  unpaired: "offline",
  checking: "checking",
  connected: "connected",
  reconnecting: "reconnecting",
  unreachable: "unreachable",
  offline: "offline",
  unauthorized: "unreachable",
};

const THEME_OF_MODE: Record<ThemeMode, ThemeChoice> = { system: "auto", light: "light", dark: "dark" };
const MODE_OF_THEME: Record<ThemeChoice, ThemeMode> = { auto: "system", light: "light", dark: "dark" };

interface ShellInfo {
  /** Open the system menu again, open: the address /menu asks for it, over Home. */
  openMenu: () => void;
  /** The PC holds an account: the Live tab lists Accounts then. */
  hasAccount: boolean;
}

const ShellContext = createContext<ShellInfo>({ openMenu: () => undefined, hasAccount: false });

export function useShell(): ShellInfo {
  return useContext(ShellContext);
}

/** Open an address of the design in the app: a view of a tab, or a screen of today. */
export function useOpenAddress(): (address: string) => void {
  const router = useRouter();
  return useCallback((address: string) => router.navigate(routeOfAddress(address) as never), [router]);
}

/** The accounts the PC holds and how many need the person to sign in, read once for the PC (as built: an error shows
 * Accounts, so its screen can name the code). */
function useAccountsSummary(): { hasAccount: boolean; needsAuth: number } {
  const { transport } = useConnection();
  // What was read belongs to the transport it was read from: another PC starts from nothing.
  const [read, setRead] = useState<{ from: unknown; hasAccount: boolean; needsAuth: number } | null>(null);
  useEffect(() => {
    if (!transport) {
      return undefined;
    }
    let cancelled = false;
    createHomeApi(transport)
      .live()
      .then(
        (accounts) => {
          if (!cancelled) {
            setRead({ from: transport, hasAccount: accounts.length > 0, needsAuth: accounts.filter((account) => account.status === "needs_auth").length });
          }
        },
        () => {
          if (!cancelled) setRead({ from: transport, hasAccount: true, needsAuth: 0 });
        },
      );
    return () => {
      cancelled = true;
    };
  }, [transport]);
  return transport && read?.from === transport ? read : { hasAccount: false, needsAuth: 0 };
}

/** The time the screens measure "ago" against: the clock, moved on once a minute. It makes no request. */
function useMinuteClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const open = useOpenAddress();
  const { state, server, pairing, retry } = useConnection();
  const { counts, state: alertsState } = useAlertCounts();
  const { mode, setMode } = useTheme();
  const { latest } = useUpdateNotice();
  const { hasAccount, needsAuth } = useAccountsSummary();
  const now = useMinuteClock();
  const [menuKey, setMenuKey] = useState<number | undefined>(undefined);
  const openMenu = useCallback(() => setMenuKey((key) => (key ?? 0) + 1), []);
  const chatPanel = useChatPanel();

  const serverName = server?.name ?? pairing?.serverName ?? "the PC";
  const version = server?.version ?? pairing?.serverVersion ?? null;
  const connection = CONNECTION[state];
  const dimmed = connection !== "connected" || alertsState === "error";
  const alerts: ShellAlerts | null = alertsState === "forbidden" ? null : { unread: counts?.unread ?? 0, worst: counts?.worst ?? null };

  // What the system menu names: the PC and its version, and a newer release a check found. The rest of the PC's
  // shell (jobs, paper, accounts, devices) is the PC's and is not read here.
  const shell = useMemo<ShellView>(
    () => ({
      server: { ok: state === "connected", version },
      server_name: serverName,
      jobs: { running: 0, queued: 0 },
      paper: { state: "none", session_id: null },
      live: { live: 0, halted: 0, needs_auth: needsAuth },
      accounts: [],
      remote: { running: true, devices_active: 0, pending_codes: 0 },
      alerts: { unread: counts?.unread ?? 0, worst: counts?.worst ?? null, newest: counts?.newest ?? null },
      update: latest ? { current: version ?? "", latest, available: true } : null,
      locale: "en",
      theme: THEME_OF_MODE[mode],
    }),
    [counts, latest, mode, needsAuth, serverName, state, version],
  );

  const host = pairing ? `${pairing.host}:${pairing.port}` : "";

  return (
    <ShellContext.Provider value={{ openMenu, hasAccount }}>
      <AppShellView
        address={designAddressOf(pathname)}
        href={routeOfAddress}
        onOpen={open}
        tabs={TAB_OPEN}
        connection={connection}
        serverName={serverName}
        host={host}
        onRetry={() => void retry()}
        hasAccount={hasAccount}
        needsAuth={needsAuth}
        alerts={alerts}
        alertsDimmed={dimmed}
        shell={shell}
        theme={THEME_OF_MODE[mode]}
        onTheme={(choice) => setMode(MODE_OF_THEME[choice])}
        viewsUnder={VIEWS_UNDER_TITLE.has(pathname)}
        chatPanel={chatPanel}
        menuKey={menuKey}
        menuOpen={menuKey !== undefined}
      >
        <NowProvider now={now}>
          <UpdatingMark />
          {children}
        </NowProvider>
      </AppShellView>
    </ShellContext.Provider>
  );
}
