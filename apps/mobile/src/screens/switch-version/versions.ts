import type { AccountStrategy, AssignmentRow, AssignTarget, StrategyRow, VersionRef } from "../../design/contract/strategies";
import type { Option } from "../../design/primitives";
import { membersText, methodName, versionName } from "../strategy-shared/words";

// The words and the choices of "the version an account runs" (Spec 16 sections 18.17 to 18.19), used by the
// account rows, Account detail and Paper.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "8 Dec 07:00", in the viewer's zone. The mock viewer is in ICT (UTC+7); the port reads the viewer's zone. */
export function shortBarTime(iso: string, minutes = 420): string {
  const local = new Date(Date.parse(iso) + minutes * 60_000);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${local.getUTCDate()} ${MONTHS[local.getUTCMonth()] ?? ""} ${two(local.getUTCHours())}:${two(local.getUTCMinutes())}`;
}

/** "crypto_core@2"; "No strategy" for an account that never ran one, "No version" after an unassign. */
export function activeText(strategy: AccountStrategy | null): string {
  if (strategy === null) {
    return "No strategy";
  }
  return strategy.active ? versionName(strategy.active.name, strategy.active.version) : "No version";
}

/** "@3 from 8 Dec 07:00" while a change waits for its bar; null when none does. */
export function pendingText(strategy: AccountStrategy | null): string | null {
  const pending = strategy?.pending;
  if (!pending) {
    return null;
  }
  // `connectors accounts` names the pending version and not its bar (Spec 40 section 11.1): without a time the line stops at the name.
  const from = pending.effective_from === "" ? "" : ` from ${shortBarTime(pending.effective_from)}`;
  if (pending.name === null || pending.version === null) {
    return `Unassigned${from}`;
  }
  const same = strategy.active?.name === pending.name;
  return `${same ? `@${pending.version}` : versionName(pending.name, pending.version)}${from}`;
}

/** The whole line in one string: "crypto_core@2, Refit due, @3 from 8 Dec 07:00". */
export function versionSentence(strategy: AccountStrategy | null): string {
  return [activeText(strategy), strategy?.active?.due ? "Refit due" : null, pendingText(strategy)].filter(Boolean).join(", ");
}

/** The version that was active before the current one, as `--rollback` takes it, from the account's changes
 * (newest first). */
export function rollbackTarget(history: readonly AssignmentRow[]): VersionRef | null {
  const [current, ...earlier] = history;
  const found = earlier.find((row) => row.strategy !== null && (row.strategy !== current?.strategy || row.version !== current?.version));
  return found?.strategy && found.version !== null ? { strategy: found.strategy, version: found.version } : null;
}

/** "Assigned crypto_core@2", "Rolled back to crypto_core@1", "Unassigned". */
export function changeText(row: Pick<AssignmentRow, "action" | "strategy" | "version">): string {
  if (row.strategy === null || row.version === null) {
    return "Unassigned";
  }
  const name = versionName(row.strategy, row.version);
  return row.action === "rollback" ? `Rolled back to ${name}` : `Assigned ${name}`;
}

/** Every version of every strategy, newest first within each: what Switch version offers. Versions are numbered
 * from 1 without a gap (Spec 40 section 1). The one that runs, or waits to, is shown and cannot be picked. */
export function versionOptions(rows: readonly StrategyRow[], strategy: AccountStrategy | null): Option[] {
  const running = strategy?.active ? versionName(strategy.active.name, strategy.active.version) : null;
  const pending = strategy?.pending?.name && strategy.pending.version !== null ? versionName(strategy.pending.name, strategy.pending.version) : null;
  return rows.flatMap((row) =>
    Array.from({ length: row.versions }, (_, index) => {
      const version = row.versions - index;
      const value: AssignTarget = versionName(row.name, version);
      const state = value === running ? "Runs now" : value === pending ? "Waits for its bar" : null;
      return {
        value,
        label: value,
        group: row.name,
        disabled: state !== null,
        detail: state ?? (version === row.newest.version ? `${membersText(row.newest.members)}, ${methodName(row.newest.method)}` : undefined),
      };
    }),
  );
}
