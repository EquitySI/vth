// Pairing as a state and a reducer (Spec 30 section 12.8), for the Pair page and for the sheet over Computers: type the
// address and the code, check the address, pair, and what each failure leaves in the form. Pure.

import type { CodeAnswer } from "../../design/contract/devices";
import {
  formatCodeInput,
  formatHostPort,
  normalizeCrockfordCode,
  parseAddress,
  parsePairLink,
  type AddressErrorKind,
  type PairAddress,
} from "./link";

export type PairStep = "enter" | "confirm" | "pairing" | "paired" | "error";

export type PairFailure =
  /** `link`: from an opened app link rather than a typed address (Spec 30 section 5.7). */
  | { kind: AddressErrorKind; link?: boolean }
  /** `answer` is null when the computer does not say which; `triesLeft` counts the wrong codes it still takes. */
  | { kind: "CODE"; answer: CodeAnswer | null; triesLeft: number | null }
  | { kind: "UNREACHABLE" }
  /** It showed another certificate than the one of the link: nothing was sent. */
  | { kind: "CERTIFICATE" }
  /** The computer said no; the message is its own. */
  | { kind: "REFUSED"; message: string }
  /** It did not end here on the device. */
  | { kind: "FAILED"; message: string };

export interface PairState {
  step: PairStep;
  /** As typed, or the prefilled app link. */
  address_text: string;
  target: PairAddress | null;
  /** As shown: `ABCD-EFGH`. */
  code: string;
  device_name: string;
  /** The "not encrypted" tick of a public address. */
  public_ack: boolean;
  /** The certificate fingerprint of an encrypted link was compared with the one the computer shows. */
  fp_confirmed: boolean;
  error: PairFailure | null;
  /** The lock of the address that answered too many wrong codes. */
  lock: { address: string; seconds: number } | null;
  /** The request has had no answer for a while: "Still working...". */
  slow: boolean;
  /** The computer that was paired. */
  paired: { id: string; name: string } | null;
}

export type PairAction =
  | { type: "link"; url: string }
  | { type: "address"; text: string }
  | { type: "code"; text: string }
  | { type: "device-name"; text: string }
  | { type: "ack"; checked: boolean }
  | { type: "fp-confirm"; checked: boolean }
  | { type: "next" }
  | { type: "back" }
  | { type: "pair" }
  | { type: "slow" }
  /** The person stopped waiting: back to the address to check. */
  | { type: "cancel" }
  | { type: "paired"; id: string; name: string }
  | { type: "failed"; failure: PairFailure }
  | { type: "locked"; seconds: number }
  | { type: "tick" };

export function initialPair(deviceName: string): PairState {
  return {
    step: "enter",
    address_text: "",
    target: null,
    code: "",
    device_name: deviceName,
    public_ack: false,
    fp_confirmed: false,
    error: null,
    lock: null,
    slow: false,
    paired: null,
  };
}

export const NAME_MAX = 64;

/** What is wrong with the name of this device: 1 to 64 characters after trimming, none of them a control character
 * (Spec 30 section 3.4). */
export function nameProblem(name: string): string | null {
  const trimmed = name.trim();
  const length = Array.from(trimmed).length;
  if (length === 0) {
    return "Type a name for this device, so you know it in the list.";
  }
  if (length > NAME_MAX) {
    return `Use at most ${NAME_MAX} characters; this name has ${length}.`;
  }
  return /[\u0000-\u001F\u007F-\u009F]/.test(trimmed) ? "Remove the control characters from this name." : null;
}

export function canNext(state: PairState): boolean {
  return state.address_text.trim() !== "" && normalizeCrockfordCode(state.code) !== null;
}

/** The seconds left before this computer takes another code; 0 when it is not locked. */
export function lockSeconds(state: PairState): number {
  const { lock, target } = state;
  if (!lock || !target) return 0;
  return lock.address === formatHostPort(target.host, target.port) ? lock.seconds : 0;
}

/** What is drawn: the form of the address and the code, the check of the address with all that came after it, or the end. */
export function layoutOf(state: PairState): "form" | "check" | "paired" {
  if (state.step === "paired") return "paired";
  if (!state.target || state.step === "enter" || state.error?.kind === "CODE") return "form";
  return "check";
}

export function pairReducer(state: PairState, action: PairAction): PairState {
  // While the request is on its way, and once paired, nothing but its answer changes the screen.
  const busy = state.step === "pairing" || state.step === "paired";

  switch (action.type) {
    case "link": {
      if (busy || action.url === state.address_text) return state;
      // A code typed for one computer is never carried to the address of a link that arrives later.
      const valid = parsePairLink(action.url) !== null;
      return {
        ...state,
        step: valid ? "enter" : "error",
        address_text: action.url,
        target: null,
        code: "",
        public_ack: false,
        fp_confirmed: false,
        error: valid ? null : { kind: "BAD_ADDRESS", link: true },
      };
    }
    case "address":
      return busy
        ? state
        : {
            ...state,
            step: "enter",
            address_text: action.text,
            target: null,
            public_ack: false,
            fp_confirmed: false,
            error: null,
          };
    case "code":
      return busy ? state : { ...state, step: "enter", code: formatCodeInput(action.text), error: null };
    case "device-name":
      return busy ? state : { ...state, device_name: action.text };
    case "ack":
      return busy ? state : { ...state, public_ack: action.checked };
    case "fp-confirm":
      return busy ? state : { ...state, fp_confirmed: action.checked };
    case "next": {
      if (busy || !canNext(state)) return state;
      const parsed = parseAddress(state.address_text);
      if (!parsed.ok) {
        return { ...state, step: "error", target: null, error: { kind: parsed.kind } };
      }
      return { ...state, step: "confirm", target: parsed.target, public_ack: false, fp_confirmed: false, error: null };
    }
    case "back":
      return busy ? state : { ...state, step: "enter", public_ack: false, fp_confirmed: false, error: null };
    case "pair":
      return busy ? state : { ...state, step: "pairing", error: null, slow: false };
    case "slow":
      return state.step === "pairing" ? { ...state, slow: true } : state;
    case "cancel":
      return state.step === "pairing" ? { ...state, step: "confirm", slow: false } : state;
    case "paired":
      return { ...state, step: "paired", code: "", error: null, slow: false, paired: { id: action.id, name: action.name } };
    case "failed":
      return {
        ...state,
        step: "error",
        slow: false,
        // Typed again: a wrong code is not the one that is shown, a used or expired one cannot work again.
        code: action.failure.kind === "CODE" ? "" : state.code,
        error: action.failure,
      };
    case "locked":
      return state.target
        ? {
            ...state,
            step: "confirm",
            error: null,
            slow: false,
            lock: { address: formatHostPort(state.target.host, state.target.port), seconds: action.seconds },
          }
        : state;
    case "tick": {
      if (!state.lock) return state;
      const seconds = state.lock.seconds - 1;
      return { ...state, lock: seconds > 0 ? { ...state.lock, seconds } : null };
    }
  }
}
