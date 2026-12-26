import type { AccountStrategy } from "../../design/contract/strategies";

// The words of "the version an account runs" (Spec 16 sections 18.19 and 18.40), used by the rows of Live and an account's page.

const versionName = (strategy: string, version: number) => `${strategy}@${version}`;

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
