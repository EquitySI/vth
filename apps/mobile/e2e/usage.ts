// The sums of Usage, read with the app's own call as the screen reads them (Spec 30 section 6.10). No turn runs meanwhile, so
// the script can ask the command line for the same time and compare.
import { USAGE_PERIODS, startOf } from "../src/screens/usage/usage";
import { readUsage } from "../src/screens/usage/client";
import { check, milestone, type Phone } from "./client";

export async function usageStep({ transport }: Phone): Promise<void> {
  const now = new Date();
  const { totals, harnesses } = await readUsage(transport, now);
  check(totals.today.turns > 0, "Usage has no turn of today");
  milestone("usage", {
    until: new Date().toISOString(),
    periods: USAGE_PERIODS.map((period) => {
      const { turns, tokens, cost, silent } = totals[period];
      return { since: startOf(period, now), turns, tokens, cost, silent };
    }),
    harnesses,
  });
}
