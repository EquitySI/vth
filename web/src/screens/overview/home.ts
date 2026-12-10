import type { LiveAccount } from "../../design/contract/overview";
import { formatCount } from "../shared/format";
import { liveCounts } from "./overview";

// What Home says in words: the live accounts at a glance. A pure function, so the words are tested.

/** `can_halt` (Spec 16 section 13.1): an account that is not halted yet, whatever its status. A halt only stops orders, so
 * it is offered before there is anything to stop. */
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
