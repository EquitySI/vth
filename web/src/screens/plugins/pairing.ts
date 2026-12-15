import { reasonOf } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";

// Pairing the page (PLG-45, docs/api/plugins-changes.md "Pairing the page"): a Python package, a profile or a dataset
// changes by click only from a page the person paired. The page asks the server for a code (`session/pair`), the
// server writes it on the terminal that runs `vth serve`, the person types it into the box and the page sends it once
// (`session/confirm`). The typed code lives only in the box's input while the person types: this state never holds
// it, and the box is emptied after every try, on cancel, when the code expires and when it is void.

/** How long the server keeps a code, and how many wrong tries void it. */
export const CODE_SECONDS = 120;
export const CODE_TRIES = 5;

/** The characters of a code: Crockford base32 (no I, L, O or U). */
const CODE = /^[0-9ABCDEFGHJKMNPQRSTVWXYZ]{8}$/;

/** The code as the server reads it: no space, no dash, upper case. */
export const normalCode = (typed: string): string => typed.replace(/[\s-]/g, "").toUpperCase();

export const isCode = (typed: string): boolean => CODE.test(normalCode(typed));

export type Pairing =
  /** `session/pair` is on its way. */
  | { state: "asking" }
  /** A code is on the terminal until `expires_at`; `wrong` tries were refused so far. */
  | { state: "offered"; expires_at: string; wrong: number; checking: boolean }
  | { state: "expired" }
  /** Five wrong codes: the server voided it. */
  | { state: "locked" }
  /** The server cannot show a code: the command line is the way. */
  | { state: "no_terminal"; message: string }
  | { state: "failed"; error: ErrorView };

export type PairingAction =
  | { type: "ask" }
  | { type: "offered"; expires_at: string }
  | { type: "check" }
  | { type: "refused"; error: ErrorView }
  | { type: "expire" };

/** What a refusal of `session/pair` or `session/confirm` means for the box. */
export function pairingAfter(pairing: Pairing, error: ErrorView): Pairing {
  switch (reasonOf(error)) {
    case "no_terminal":
      return { state: "no_terminal", message: error.message };
    case "code_wrong":
      if (pairing.state === "offered") {
        const wrong = pairing.wrong + 1;
        return wrong >= CODE_TRIES ? { state: "locked" } : { ...pairing, wrong, checking: false };
      }
      return { state: "locked" };
    case "code_void":
      return { state: "locked" };
    case "code_expired":
    case "code_unknown":
      return { state: "expired" };
    default:
      return { state: "failed", error };
  }
}

export function pairingStep(pairing: Pairing, action: PairingAction): Pairing {
  switch (action.type) {
    case "ask":
      return { state: "asking" };
    case "offered":
      return { state: "offered", expires_at: action.expires_at, wrong: 0, checking: false };
    case "check":
      return pairing.state === "offered" ? { ...pairing, checking: true } : pairing;
    case "refused":
      return pairingAfter(pairing, action.error);
    case "expire":
      return pairing.state === "offered" ? { state: "expired" } : pairing;
  }
}

/** How many tries are left before the code is void. */
export const triesLeft = (pairing: Extract<Pairing, { state: "offered" }>): number => CODE_TRIES - pairing.wrong;

export const PAIR_TITLE = "Pair this page with the terminal";

export const PAIR_WHY =
  "A Python package runs code with your rights, and a profile or a dataset changes what your backtests read, so vth asks for a code that only the person at its terminal can see.";

export const PAIR_WHERE = "A code appears in the terminal where vth serve runs. Type it here.";

export const PAIR_GRANT = "Once paired, this page changes packages, profiles and datasets by click for 15 minutes.";

export const NO_TERMINAL_TITLE = "This server cannot show a code";

/** Above the list, and on a detail: what the first click of a package, a profile or a dataset does. */
export const PAIR_NOTE =
  "The first click pairs this page: a code appears in the terminal where vth serve runs, and you type it into the page. The pairing lasts 15 minutes.";

export const PAIR_FIRST = "The first click pairs this page: a code appears in the terminal where vth serve runs.";

/** The box as it stands at `now`: an offered code past its 120 seconds is expired, whatever the server said last. */
export function pairingAt(pairing: Pairing, now: Date): Pairing {
  return pairing.state === "offered" && new Date(pairing.expires_at).getTime() <= now.getTime() ? { state: "expired" } : pairing;
}
