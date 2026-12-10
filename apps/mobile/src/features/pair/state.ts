// The Pair screen as a state and a reducer (Spec 30 section 12.8): type the address and the code,
// check the address, pair, and what each failure leaves in the form. Pure.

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

export type PairFailureKind =
  | AddressErrorKind
  | "PAIR_CODE_INVALID"
  | "NETWORK"
  | "TIMEOUT"
  | "VALIDATION";

export interface PairFailure {
  kind: PairFailureKind;
  /** The server's own message; read for VALIDATION only. */
  message: string;
  /** BAD_ADDRESS from an opened app link rather than a typed address (Spec 30 section 5.7). */
  link?: boolean;
}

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
  /** The tick of an encrypted link: the person compared the certificate fingerprint with the PC's by eye. */
  fp_confirmed: boolean;
  error: PairFailure | null;
  /** The pairing lock of one PC (429): it outlasts a step back and an edit. */
  lock: { address: string; seconds: number } | null;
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
  | { type: "paired" }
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
  };
}

/** 1 to 64 characters after trimming, none of them a control character (Spec 30 section 3.4). */
export function validDeviceName(name: string): boolean {
  const trimmed = name.trim();
  const length = Array.from(trimmed).length;
  return length >= 1 && length <= 64 && !/[\u0000-\u001F\u007F-\u009F]/.test(trimmed);
}

export function canNext(state: PairState): boolean {
  return state.address_text.trim() !== "" && normalizeCrockfordCode(state.code) !== null;
}

/** The seconds left before this PC takes another code; 0 when it is not locked. */
export function lockSeconds(state: PairState): number {
  const { lock, target } = state;
  if (!lock || !target) return 0;
  return lock.address === formatHostPort(target.host, target.port) ? lock.seconds : 0;
}

/** The confirm step is shown for everything that happens after the address was accepted. */
export function onConfirmStep(state: PairState): boolean {
  if (!state.target) return false;
  if (state.step === "error") {
    return state.error?.kind !== "PAIR_CODE_INVALID";
  }
  return state.step !== "enter";
}

export function pairReducer(state: PairState, action: PairAction): PairState {
  // While the request is on its way, and once paired, nothing but its answer changes the screen.
  const busy = state.step === "pairing" || state.step === "paired";

  switch (action.type) {
    case "link": {
      if (busy || action.url === state.address_text) return state;
      // A code typed for one PC is never carried to the address of a link that arrives later.
      const valid = parsePairLink(action.url) !== null;
      return {
        ...state,
        step: valid ? "enter" : "error",
        address_text: action.url,
        target: null,
        code: "",
        public_ack: false,
        fp_confirmed: false,
        error: valid ? null : { kind: "BAD_ADDRESS", message: "", link: true },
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
      return busy
        ? state
        : { ...state, step: "enter", code: formatCodeInput(action.text), error: null };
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
        return {
          ...state,
          step: "error",
          target: null,
          error: { kind: parsed.kind, message: "" },
        };
      }
      return {
        ...state,
        step: "confirm",
        target: parsed.target,
        public_ack: false,
        fp_confirmed: false,
        error: null,
      };
    }
    case "back":
      return busy ? state : { ...state, step: "enter", public_ack: false, fp_confirmed: false, error: null };
    case "pair":
      return busy ? state : { ...state, step: "pairing", error: null };
    case "paired":
      return { ...state, step: "paired", code: "", error: null };
    case "failed":
      return {
        ...state,
        step: "error",
        // A wrong, used or expired code cannot work again.
        code: action.failure.kind === "PAIR_CODE_INVALID" ? "" : state.code,
        error: action.failure,
      };
    case "locked":
      return state.target
        ? {
            ...state,
            step: "confirm",
            error: null,
            lock: {
              address: formatHostPort(state.target.host, state.target.port),
              seconds: action.seconds,
            },
          }
        : state;
    case "tick": {
      if (!state.lock) return state;
      const seconds = state.lock.seconds - 1;
      return { ...state, lock: seconds > 0 ? { ...state.lock, seconds } : null };
    }
  }
}
