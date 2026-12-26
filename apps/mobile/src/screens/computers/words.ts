import type { ComputerRoute, ComputerState } from "../../design/contract/computers";

// The Computers page in words, beside the state and route words it shares with the switcher (app-shell/computers.ts).

/** How this device reaches a computer, in a sentence. */
export const ROUTE_TEXT: Readonly<Record<ComputerRoute, string>> = {
  lan: "Directly, while both are on the same local network.",
  vpn: "Through your private VPN, from anywhere it is on.",
  relay: "Through a relay between the two, when neither reaches the other.",
  public: "Over the internet, at a public address.",
};

/** What to do about a computer that does not answer; null when it does. */
export const STATE_HELP: Readonly<Record<Exclude<ComputerState, "revoked">, { title: string; text: string } | null>> = {
  connected: null,
  connecting: null,
  reconnecting: { title: "The connection was lost", text: "The app keeps trying. What you see is from when it last answered." },
  unreachable: { title: "It does not answer", text: "Check that it is on and awake, that Vector Trading runs there, and that this device is on the same network or VPN." },
};
