// The runs of the PC, and a command the scope of a phone does not have.
import { check, expectForbidden, listRuns, milestone, type Phone } from "./client";

/** The id of the newest run: the one the backtest step stored. */
export async function runsStep({ transport }: Phone): Promise<string> {
  const page = await listRuns(transport);
  check(page.total >= 1, "runs list is empty; the backtest step did not store a run");
  check(page.items.length >= 1, "runs list returned no items");
  milestone("runs", { total: page.total, items: page.items.length, first: page.items[0].id });
  return page.items[0].id;
}

export async function forbiddenStep({ transport }: Phone): Promise<void> {
  const forbidden = await expectForbidden(transport);
  check(forbidden.kind === "FORBIDDEN_COMMAND", "a forbidden command returned another error");
  check(forbidden.status === 403, "a forbidden command returned another status");
  check(forbidden.details.command === "backtest", "the refused command is wrong");
  check(forbidden.details.reason === "command", "the refusal reason is wrong");
  milestone("forbidden", {
    status: forbidden.status,
    kind: forbidden.kind,
    command: forbidden.details.command,
    reason: forbidden.details.reason,
  });
}
