import type { PairedComputer } from "../computers";

// What `useConnection` says of the one computer that a test pairs by hand: `{ state, transport, ...pairedAs(pairing) }`.

interface PairingLike {
  deviceId: string;
  serverName: string;
  host: string;
  port: number;
  pairedAt: string;
}

export function pairedRow(pairing: PairingLike, more: Partial<PairedComputer> = {}): PairedComputer {
  return {
    id: pairing.deviceId,
    scheme: "http",
    host: pairing.host,
    port: pairing.port,
    serverName: pairing.serverName,
    serverVersion: "0.3.0",
    name: null,
    pairedAt: pairing.pairedAt,
    revokedAt: null,
    unread: false,
    pinned: false,
    link: { state: "connected", error: null, me: null },
    seen: null,
    work: null,
    ...more,
  };
}

export const pairedAs = <T extends PairingLike>(pairing: T | null) => ({
  pairing,
  computer: pairing?.deviceId ?? null,
  computers: pairing ? [pairedRow(pairing)] : [],
  opening: null,
  unreadable: false,
  known: () => null,
});
