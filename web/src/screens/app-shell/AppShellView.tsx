import { useState, type ReactNode } from "react";
import { DEFAULT_TABS, type PlaceId } from "../../design/contract/appPrefs";
import { AppShell, Notice, useViewportWidth, widthClassOf } from "../../design/primitives";
import { useAppPrefs } from "../shared/appPrefs";
import { MoreSheet } from "./MoreSheet";
import { APP_PLACES, appPlaceOf, splitPlaces } from "./places";

// The app shell (UX-12), the web below 1 024 px: the places in the person's own order, in a bottom bar with More on a phone
// and in a side rail with Arrange on a tablet; the server's name and state under every place's title; and the connection
// banner. Which places there are and where an address lands: see `places.ts`.

export type Connection = "checking" | "connected" | "reconnecting" | "unreachable" | "offline";

/** The word and dot of a connection: under a large title, and in Settings. */
export const CONNECTION_STATE = {
  checking: { word: "Checking", tone: "muted" },
  connected: { word: "Connected", tone: "success" },
  reconnecting: { word: "Reconnecting", tone: "warning" },
  unreachable: { word: "Unreachable", tone: "danger" },
  offline: { word: "Offline", tone: "danger" },
} as const;

/** The link of this window to its server, as the shell hands it to the pages under it (Settings). */
export interface AppLink {
  connection: Connection;
  serverName: string;
  /** Its address in this window, `host:port`. */
  host: string;
  /** The version of vth there; null until it is read. */
  version: string | null;
  /** Read the server's state again: the reads of the banner's Retry. */
  onRetry: () => void;
}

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

export interface AppShellViewProps extends Omit<AppLink, "version"> {
  /** The open address. */
  address: string;
  onOpen: (address: string) => void;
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

export function AppShellView({ address, onOpen, connection, serverName, host, onRetry, children }: AppShellViewProps) {
  const { prefs, change } = useAppPrefs();
  const [arranging, setArranging] = useState(false);
  const phone = widthClassOf(useViewportWidth()) === "phone";
  const place = appPlaceOf(address);
  const { bar, more } = splitPlaces(prefs.tabs);
  const close = () => setArranging(false);
  return (
    <AppShell
      destinations={bar}
      more={more}
      active={place}
      onNavigate={(id) => onOpen(APP_PLACES[id as PlaceId].address)}
      onMore={() => setArranging(true)}
      host={{ name: serverName, ...CONNECTION_STATE[connection] }}
      banner={banner(connection, serverName, host, onRetry)}
      sheet={
        arranging ? (
          <MoreSheet
            order={prefs.tabs}
            current={place}
            phone={phone}
            onOrder={(tabs) => change({ tabs })}
            onReset={() => change({ tabs: DEFAULT_TABS })}
            onOpen={(id) => {
              close();
              onOpen(APP_PLACES[id].address);
            }}
            onClose={close}
          />
        ) : null
      }
    >
      {children}
    </AppShell>
  );
}
