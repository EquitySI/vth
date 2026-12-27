import { useMemo } from "react";
import { classifyHost, getEncryptionBadge } from "../../connection/address";
import { isPinningAvailable } from "../../api/tls";
import type { ConnectionState } from "../../connection/machine";
import type { PairedComputer } from "../../connection/computers";
import { useConnection } from "../../connection/provider";
import type { ScreenState } from "../../design/contract/common";
import type { Computer, ComputerRoute, ComputerState } from "../../design/contract/computers";
import type { DotTone } from "../../design/primitives";
import { formatHostPort } from "../../features/pair/link";
import { emptyState, fullState } from "../shared/state";

// The computers of this device, and a paired computer in words: the line under a title, the Feed's card and a chat say the
// same thing the same way.

export const COMPUTERS_ADDRESS = "/computers";
export const PAIR_ADDRESS = `${COMPUTERS_ADDRESS}?pair=1`;
export const computerAddress = (id: string): string => `${COMPUTERS_ADDRESS}/${encodeURIComponent(id)}`;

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

/** What protects the way to a computer. "Encrypted, pinned" only when this build checks the certificate on every request. */
function encryptionOf({ scheme, host, pinned }: PairedComputer): string {
  if (scheme === "https" && pinned) {
    return isPinningAvailable() ? "Encrypted, pinned" : "Encrypted, not pinned";
  }
  const badge = getEncryptionBadge(host);
  return badge.badge === "VPN" ? (badge.subtitle ?? badge.badge) : badge.badge;
}

/** A paired computer as the lists show it. */
export function computerOf(paired: PairedComputer): Computer {
  const { link, seen } = paired;
  return {
    id: paired.id,
    name: paired.name ?? link?.me?.server.name ?? seen?.name ?? paired.serverName,
    // Without a key only pairing it again helps, unless its entry could just not be read.
    state: link ? STATE[link.state] : paired.unread ? "unreachable" : "revoked",
    route: ROUTE[classifyHost(paired.host)],
    address: formatHostPort(paired.host, paired.port),
    encryption: encryptionOf(paired),
    version: link?.me?.server.version ?? seen?.version ?? (paired.serverVersion || null),
    last_seen: seen?.at ?? null,
    paired_at: paired.pairedAt,
    revoked_at: paired.revokedAt,
    working: paired.work?.working ?? null,
    waiting: paired.work?.waiting ?? null,
  };
}

/** Two computers can have one name: then the address is in it, so a list and a question say which one is meant. */
export function toldApart(rows: readonly Computer[]): Computer[] {
  return rows.map((row) => (rows.some((other) => other.id !== row.id && other.name === row.name) ? { ...row, name: `${row.name} (${row.address})` } : row));
}

export interface Computers {
  state: ScreenState<Computer[]>;
  /** The id of the one the app is on; null when nothing is paired. */
  current: string | null;
  /** The id of the one that was just chosen, until it answered or the time for that is over. */
  opening: string | null;
}

export function useComputers(): Computers {
  const { computers, computer, opening } = useConnection();
  return useMemo(() => {
    const rows = toldApart(computers.map(computerOf));
    const state = rows.length === 0 ? emptyState(rows, "") : fullState(rows, "");
    return { state: { ...state, fetched_at: null }, current: computer, opening };
  }, [computers, computer, opening]);
}

/** The name of the computer the app is on when there is more than one: a question about it says which. */
export function useNamedComputer(): string | undefined {
  const { state, current } = useComputers();
  const rows = state.data ?? [];
  return rows.length > 1 ? rows.find((row) => row.id === current)?.name : undefined;
}

/** Why the app has no computer to show; null when one is usable, or when none was ever paired. */
export function unpairedNotice(computers: readonly PairedComputer[]): string | null {
  if (computers.length === 0 || computers.some((computer) => computer.link)) {
    return null;
  }
  return computers.some((computer) => computer.revokedAt !== null)
    ? "This device was unpaired on the computer. Pair it again."
    : "The key of the pairing is not on this device any more. Pair it again.";
}
