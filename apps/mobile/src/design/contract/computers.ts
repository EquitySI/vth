import type { IsoTime } from "./common";

// The computers a phone or a tablet is paired with: the line under a page's title, the Computers card of the Feed and the
// computer named on a chat. One of them is the one the app is on; every other screen shows that one's data. A relay does not
// exist, and no computer says that it is the main: nothing of the app shows either.

/** connected: answers now. connecting: being tried. reconnecting: the link was lost and is tried again. unreachable: did
 * not answer. revoked: this device was unpaired there, so only pairing it again helps. */
export type ComputerState = "connected" | "connecting" | "reconnecting" | "unreachable" | "revoked";

/** How the device reaches it: the address classes of Spec 30 section 5.2 a phone can have, and a relay. */
export type ComputerRoute = "lan" | "vpn" | "relay" | "public";

export interface Computer {
  id: string;
  /** `server.name` of `remote status`, or the name this device gave it. */
  name: string;
  /** The main: it keeps the agents, the data and the accounts, and the other computers work with it. */
  main?: boolean | undefined;
  state: ComputerState;
  /** null when its address does not say. */
  route: ComputerRoute | null;
  /** host:port, without a scheme. */
  address: string;
  /** Whether what is sent to it is encrypted, and by what; left out when it is not known. */
  encryption?: string | undefined;
  /** The vth it runs; null until it has answered once. */
  version: string | null;
  /** When it last answered; null when it is not known. */
  last_seen: IsoTime | null;
  paired_at: IsoTime;
  /** revoked: when it unpaired this device, as it said; null: this device lost its key for it, so it is paired again too. */
  revoked_at?: IsoTime | null | undefined;
  /** Chats with an agent at work there; null when it is not known. */
  working: number | null;
  /** Questions and approvals that wait for the person there; null when it is not known. */
  waiting: number | null;
}
