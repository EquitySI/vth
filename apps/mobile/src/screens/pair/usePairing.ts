import { useEffect, useReducer, useRef, type Dispatch } from "react";
import { Platform } from "react-native";
import * as Device from "expo-device";
import { RemoteError } from "../../api/errors";
import type { CodeAnswer } from "../../design/contract/devices";
import { normalizeFingerprint } from "../../api/tls";
import { getEncryptionBadge, type EncryptionBadge } from "../../connection/address";
import { useConnection } from "../../connection/provider";
import { normalizeCrockfordCode } from "../../features/pair/link";
import { initialPair, layoutOf, lockSeconds, nameProblem, pairReducer, type PairAction, type PairState } from "../../features/pair/state";
import { SLOW_AFTER_MS } from "../shared/state";

// One pairing, for the Pair page and for the sheet over Computers: the state of features/pair/state.ts, the confirmed request sent once,
// and a lock counted down. Nothing is sent before Pair is pressed, and the code goes to the confirmed address only.

export interface Pairing {
  state: PairState;
  dispatch: Dispatch<PairAction>;
  pair: () => void;
  /** Stops waiting for the answer. */
  cancel: () => void;
  canPair: boolean;
  /** How the address is reached and whether it is encrypted; null before the address is checked. */
  badge: EncryptionBadge | null;
  /** The usable fingerprint of an encrypted link. */
  fingerprint: string | null;
  lockSeconds: number;
}

const ANSWERS: Readonly<Record<string, CodeAnswer>> = { PAIR_CODE_WRONG: "wrong", PAIR_CODE_USED: "used", PAIR_CODE_EXPIRED: "expired" };

/** What the answer to the pairing request does to the form; null when the person stopped it. */
export function failureOf(error: unknown): PairAction | null {
  if (!(error instanceof RemoteError)) {
    return { type: "failed", failure: { kind: "FAILED", message: "The app could not finish the pairing." } };
  }
  const failed = (failure: Extract<PairAction, { type: "failed" }>["failure"]): PairAction => ({ type: "failed", failure });
  switch (error.kind) {
    case "ABORTED":
      return null;
    case "PAIR_RATE_LIMITED":
      return { type: "locked", seconds: error.retryAfterS || 60 };
    case "PAIR_CODE_INVALID": {
      const left = Number(error.details["tries_left"] ?? Number.NaN);
      return failed({ kind: "CODE", answer: ANSWERS[error.details["answer"] ?? ""] ?? null, triesLeft: Number.isInteger(left) ? left : null });
    }
    case "NETWORK":
    case "TIMEOUT":
      return failed({ kind: "UNREACHABLE" });
    case "CERTIFICATE":
      return failed({ kind: "CERTIFICATE" });
    default:
      return failed({ kind: error.status > 0 ? "REFUSED" : "FAILED", message: error.message });
  }
}

export function usePairing(link?: string): Pairing {
  const connection = useConnection();
  const [state, dispatch] = useReducer(pairReducer, undefined, () => initialPair(Device.deviceName || Device.modelName || "Phone"));
  const sending = useRef<AbortController | null>(null);

  useEffect(() => {
    if (link) {
      dispatch({ type: "link", url: link });
    }
  }, [link]);

  const locked = state.lock !== null;
  useEffect(() => {
    if (!locked) {
      return undefined;
    }
    const timer = setInterval(() => dispatch({ type: "tick" }), 1000);
    return () => clearInterval(timer);
  }, [locked]);

  useEffect(() => () => sending.current?.abort(), []);

  const { target } = state;
  const fingerprint = target?.scheme === "https" && target.fp ? normalizeFingerprint(target.fp) : null;
  const badge = target ? getEncryptionBadge(target.host, target.scheme, target.fp ?? undefined) : null;
  const seconds = lockSeconds(state);
  const canPair =
    target !== null &&
    layoutOf(state) === "check" &&
    state.step !== "pairing" &&
    normalizeCrockfordCode(state.code) !== null &&
    nameProblem(state.device_name) === null &&
    seconds === 0 &&
    (target.scheme !== "https" || (fingerprint !== null && state.fp_confirmed)) &&
    (!badge?.requiresConfirm || state.public_ack);

  const pair = () => {
    const code = normalizeCrockfordCode(state.code);
    // One press sends one request: while it is on its way a second press does nothing.
    if (!target || !code || !canPair || sending.current) {
      return;
    }
    const controller = new AbortController();
    sending.current = controller;
    dispatch({ type: "pair" });
    const slow = setTimeout(() => dispatch({ type: "slow" }), SLOW_AFTER_MS);
    const over = () => {
      clearTimeout(slow);
      if (sending.current === controller) {
        sending.current = null;
      }
    };
    const to = { scheme: target.scheme, host: target.host, port: target.port, fp: target.fp ?? undefined };
    connection.pair(to, code, state.device_name.trim(), Platform.OS === "ios" ? "ios" : "android", controller.signal).then(
      ({ id, name }) => {
        over();
        if (!controller.signal.aborted) {
          dispatch({ type: "paired", id, name });
        }
      },
      (error: unknown) => {
        over();
        const action = controller.signal.aborted ? null : failureOf(error);
        if (action) {
          dispatch(action);
        }
      },
    );
  };

  const cancel = () => {
    sending.current?.abort();
    sending.current = null;
    dispatch({ type: "cancel" });
  };

  return { state, dispatch, pair, cancel, canPair, badge, fingerprint, lockSeconds: seconds };
}
