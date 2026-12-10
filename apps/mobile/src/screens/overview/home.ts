import type { LiveAccount } from "../../design/contract/overview";
import { formatCount, plural } from "../shared/format";
import { liveCounts } from "./overview";

// What the phone's Home says, in words (round 3): the live accounts at a glance and who can be halted. Pure functions, so the words are tested.

/** `can_halt` (Spec 16 section 13.1): an account that is not halted yet, whatever its status. A halt only stops
 * orders, so it is offered before there is anything to stop. */
export function canHalt(account: Pick<LiveAccount, "status">): boolean {
  return account.status !== "halted";
}

/** "1 trading, 1 halted, 2 need sign-in, 1 ready": the counts in words, a part left out when it is 0. */
export function liveSummary(live: readonly LiveAccount[]): string {
  const counts = liveCounts(live);
  const parts = [
    counts.live > 0 ? `${formatCount(counts.live)} trading` : "",
    counts.halted > 0 ? `${formatCount(counts.halted)} halted` : "",
    counts.needsAuth > 0 ? `${formatCount(counts.needsAuth)} ${counts.needsAuth === 1 ? "needs" : "need"} sign-in` : "",
    counts.ready > 0 ? `${formatCount(counts.ready)} ready` : "",
  ];
  return parts.filter(Boolean).join(", ");
}

export function needsSignInTitle(count: number): string {
  return `${plural(count, "account")} ${count === 1 ? "needs" : "need"} sign-in`;
}

export const SIGN_IN_ON_PC = "Sign in on the PC: the phone never holds a password or key.";
