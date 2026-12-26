import { useMemo } from "react";
import { classifyHost } from "../../connection/address";
import type { ConnectionState } from "../../connection/machine";
import { useConnection, type SafePairing } from "../../connection/provider";
import type { ScreenState } from "../../design/contract/common";
import type { Computer, ComputerRoute, ComputerState } from "../../design/contract/computers";
import type { DotTone } from "../../design/primitives";
import { formatHostPort } from "../../features/pair/link";
import { fullState } from "../shared/state";

// The computers of this device, and a paired computer in words: the line under a title, the Feed's card and a chat say the
// same thing the same way. The app holds one pairing, so the list has that one.

export const COMPUTER_STATE: Readonly<Record<ComputerState, { word: string; tone: Exclude<DotTone, "info"> }>> = {
  connected: { word: "Connected", tone: "success" },
  connecting: { word: "Connecting", tone: "warning" },
  reconnecting: { word: "Reconnecting", tone: "warning" },
  unreachable: { word: "Not reachable", tone: "danger" },
  revoked: { word: "Unpaired there", tone: "muted" },
};

export const ROUTE_WORDS: Readonly<Record<ComputerRoute, string>> = { lan: "Same network", vpn: "VPN", relay: "Relay", public: "Internet" };

/** What runs there, or null when it has nothing to say or it is not known. */
export function workWords(computer: Pick<Computer, "working" | "waiting">): string | null {
  if (computer.waiting) {
    return computer.waiting === 1 ? "1 waits for you" : `${computer.waiting} wait for you`;
  }
  if (computer.working) {
    return `${computer.working} working`;
  }
  return null;
}

const STATE: Readonly<Record<ConnectionState, ComputerState>> = {
  unpaired: "revoked",
  checking: "connecting",
  connected: "connected",
  reconnecting: "reconnecting",
  unreachable: "unreachable",
  offline: "unreachable",
  unauthorized: "revoked",
};

/** A name of the network does not say how the device reaches it. */
const ROUTE: Readonly<Record<ReturnType<typeof classifyHost>, ComputerRoute | null>> = { loopback: "lan", lan: "lan", vpn: "vpn", name: null, public: "public" };

/** The one pairing as a computer of the list. */
export function computerOf(pairing: SafePairing, state: ConnectionState, server: { name: string; version: string } | null): Computer {
  return {
    id: pairing.deviceId,
    name: server?.name ?? pairing.serverName,
    state: STATE[state],
    route: ROUTE[classifyHost(pairing.host)],
    address: formatHostPort(pairing.host, pairing.port),
    version: server?.version ?? pairing.serverVersion ?? null,
    last_seen: null,
    paired_at: pairing.pairedAt,
    working: null,
    waiting: null,
  };
}

export interface Computers {
  state: ScreenState<Computer[]>;
  /** The id of the one the app is on; null when nothing is paired. */
  current: string | null;
}

export function useComputers(): Computers {
  const { state, pairing, server } = useConnection();
  return useMemo(() => {
    const rows = pairing ? [computerOf(pairing, state, server)] : [];
    return { state: { ...fullState(rows, ""), fetched_at: null }, current: rows[0]?.id ?? null };
  }, [pairing, server, state]);
}

/** The name of the computer the app is on when there is more than one: a question about it says which. */
export function useNamedComputer(): string | undefined {
  const { state, current } = useComputers();
  const rows = state.data ?? [];
  return rows.length > 1 ? rows.find((row) => row.id === current)?.name : undefined;
}
