import { getEncryptionBadge } from "../../../connection/address";
import { normalizeFingerprint } from "../../../api/tls";
import { initialPair, lockSeconds, pairReducer, type PairAction, type PairFailure, type PairState } from "../../../features/pair/state";

// A pairing in each of its states, reached by its own reducer, as the page and the sheet draw it.

export const ADDRESS = "100.101.102.103:8765";
export const CODE = "abcdefgh";
export const DEVICE = "Alex's phone";

export const typed = (address = ADDRESS): PairAction[] => [
  { type: "address", text: address },
  { type: "code", text: CODE },
];
export const checked = (address = ADDRESS): PairAction[] => [...typed(address), { type: "next" }];
export const sent: PairAction[] = [...checked(), { type: "pair" }];
export const failed = (failure: PairFailure): PairAction[] => [...sent, { type: "failed", failure }];

export function pairingIn(...actions: PairAction[]) {
  const state: PairState = actions.reduce(pairReducer, initialPair(DEVICE));
  const { target } = state;
  return {
    state,
    badge: target ? getEncryptionBadge(target.host, target.scheme, target.fp ?? undefined) : null,
    fingerprint: target?.scheme === "https" && target.fp ? normalizeFingerprint(target.fp) : null,
    lockSeconds: lockSeconds(state),
    canPair: target !== null && (target.host !== "203.0.113.40" || state.public_ack) && lockSeconds(state) === 0 && state.step !== "pairing",
  };
}
