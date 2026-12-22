import type { ReactNode } from "react";
import type { ShellView } from "../../design/contract/workspace";
import { AppShell, Menu, Notice, useLang, useViewportWidth, widthClassOf, type Destination } from "../../design/primitives";
import { pathOf } from "../workspace/places";
import { systemMenu, systemPick, type ThemeChoice } from "../workspace/systemMenu";

// The app shell (UX-06), the web below 1 024 px: Chat and Agents, nothing else. A phone has them in a bottom tab bar, a
// tablet in a side rail; the system menu (theme, language) is one small button. Every other address of the web lands on
// Chat: see `appAddressOf`.

export type Connection = "checking" | "connected" | "reconnecting" | "unreachable" | "offline";

export type AppSection = "chat" | "bots";

export function appDestinations(): Destination[] {
  return [
    { id: "chat", label: "Chat", icon: "message" },
    { id: "bots", label: "Agents", icon: "bot" },
  ];
}

/** Where a destination opens. */
const APP_START: Record<AppSection, string> = { chat: "/chat", bots: "/agents" };

/** What the app has of the web: Chat (`/chat`), Agents (`/agents`, `/agents/:id`) and the pairing address. */
export function isAppAddress(address: string): boolean {
  const path = pathOf(address);
  if (path === "/pair" || path === "/chat" || path === "/agents") {
    return true;
  }
  return path.startsWith("/agents/") && path !== "/agents/schedules" && !path.startsWith("/agents/schedules/");
}

/** The address the app opens for any address of the web: its own, or Chat (the `?context=` of the web is left out). */
export function appAddressOf(address: string): string {
  return isAppAddress(address) ? address : "/chat";
}

/** The destination an address belongs to: the agent list and an agent's page are Agents, the rest is Chat. */
export function appSectionOf(address: string): AppSection {
  return isAppAddress(address) && pathOf(address).startsWith("/agents") ? "bots" : "chat";
}

/** The word and dot beside the PC's name under a large title. */
const HOST_STATE = {
  checking: { word: "Checking", tone: "muted" },
  connected: { word: "Connected", tone: "success" },
  reconnecting: { word: "Reconnecting", tone: "warning" },
  unreachable: { word: "Unreachable", tone: "danger" },
  offline: { word: "Offline", tone: "danger" },
} as const;

/** How long a server that stopped answering is "reconnecting" before it is "unreachable" with Retry. */
export const RECONNECT_MS = 30_000;

/** The connection of this window to its PC: no network, the first read on its way, the server silent for a while (or
 * longer: unreachable), or connected. */
export function connectionOf(input: { online: boolean; checking: boolean; downSince: number | null; now: number }): Connection {
  if (!input.online) {
    return "offline";
  }
  if (input.downSince !== null) {
    return input.now - input.downSince < RECONNECT_MS ? "reconnecting" : "unreachable";
  }
  return input.checking ? "checking" : "connected";
}

export interface AppShellViewProps {
  /** The open address. */
  address: string;
  onOpen: (address: string) => void;
  connection: Connection;
  serverName: string;
  host: string;
  onRetry: () => void;
  /** What the system menu names: the PC and its version. */
  shell: ShellView | null;
  theme: ThemeChoice;
  onTheme: (theme: ThemeChoice) => void;
  /** The system menu open from the start: the gallery draws it so. */
  menuOpen?: boolean | undefined;
  children: ReactNode;
}

function banner(connection: Connection, serverName: string, host: string, onRetry: () => void) {
  switch (connection) {
    case "reconnecting":
      return <Notice banner tone="warning" icon="refresh" title={`Reconnecting to ${serverName}...`} />;
    case "unreachable":
      return <Notice banner tone="danger" icon="wifiOff" title={`Cannot reach ${serverName} at ${host}`} action={{ label: "Retry", onPress: onRetry }} />;
    case "offline":
      return <Notice banner tone="warning" icon="wifiOff" title="No network on this phone" />;
    default:
      return null;
  }
}

export function AppShellView(props: AppShellViewProps) {
  const { address, onOpen } = props;
  const section = appSectionOf(address);
  const { lang, setLang } = useLang();
  const menu = systemMenu(props.shell, props.theme, lang, "app");
  const phone = widthClassOf(useViewportWidth()) === "phone";
  return (
    <AppShell
      destinations={appDestinations()}
      active={section}
      onNavigate={(id) => onOpen(APP_START[id as AppSection])}
      menu={
        <Menu
          label="Menu"
          icon="menu"
          look="tab"
          iconOnly={phone}
          side="top"
          header={menu.header}
          groups={menu.groups}
          badge={menu.badge}
          defaultOpen={props.menuOpen}
          onPick={(id) => {
            const pick = systemPick(id);
            if (pick?.type === "theme") {
              props.onTheme(pick.theme);
            } else if (pick?.type === "language") {
              setLang(pick.lang);
            }
          }}
        />
      }
      host={{ name: props.serverName, ...HOST_STATE[props.connection] }}
      banner={banner(props.connection, props.serverName, props.host, props.onRetry)}
    >
      {props.children}
    </AppShell>
  );
}
