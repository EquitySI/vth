import type { IconName, Tone } from "../../design/primitives";

// How an address class reads on the PC and on the phone (Spec 30 sections 5.2 and 6.7): the badge, what it
// means in a sentence, and whether the traffic is open. The same words on both screens.

export type Network = "loopback" | "vpn" | "lan" | "name" | "public" | "any";

export interface NetworkBadge {
  label: string;
  tone: Tone;
  icon: IconName;
  /** One sentence under the badge. */
  detail: string;
  /** The traffic is readable by others: the red line and, on the phone, the tick. */
  open: boolean;
  /** A public or all-interfaces address: red, and a phone must tick before it pairs. */
  risky: boolean;
}

const BADGES: Record<Network, NetworkBadge> = {
  loopback: {
    label: "Loopback",
    tone: "default",
    icon: "lock",
    detail: "Only this computer can connect.",
    open: false,
    risky: false,
  },
  vpn: { label: "VPN", tone: "success", icon: "shield", detail: "Encrypted by your VPN.", open: false, risky: false },
  lan: {
    label: "LAN, not encrypted",
    tone: "warning",
    icon: "alert",
    detail: "Anyone on this network can read the traffic. Use a VPN address.",
    open: true,
    risky: false,
  },
  name: {
    label: "Host name, not encrypted",
    tone: "warning",
    icon: "alert",
    detail: "The traffic is not encrypted. Use a VPN address.",
    open: true,
    risky: false,
  },
  public: {
    label: "Public address, not encrypted",
    tone: "danger",
    icon: "alert",
    detail: "Anyone who can reach this address can try to connect, and can read the traffic.",
    open: true,
    risky: true,
  },
  any: {
    label: "All interfaces, not encrypted",
    tone: "danger",
    icon: "alert",
    detail: "Every network this PC is on can reach the server, and can read the traffic.",
    open: true,
    risky: true,
  },
};

export function networkBadge(network: Network): NetworkBadge {
  return BADGES[network];
}

/** The red line under the link of a public or all-interfaces address (Spec 30 section 12.7). */
export const NOT_ENCRYPTED = "This address is not encrypted";

export const NOT_ENCRYPTED_ADVICE =
  "Anyone who can reach it can try to connect and can read what is sent, including the device token. " +
  "Use a VPN address: vth serve --remote --host auto.";
