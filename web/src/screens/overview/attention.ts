import type { Alert } from "../../design/contract/alerts";
import type { LiveAccount, RecentRun } from "../../design/contract/overview";
import type { IconName, Tone } from "../../design/primitives";
import { formatAgo } from "../shared/format";

// What needs a person on Home, in the order that matters: an account that stopped, then a critical alert, then a run
// that failed in the last day, then an account that needs to sign in. Pure functions of the data, so the rules are tested.

export interface AttentionItem {
  id: string;
  /** The word of the severity: a state is never a colour alone. */
  word: string;
  icon: IconName;
  tone: Extract<Tone, "danger" | "warning">;
  title: string;
  detail?: string | undefined;
  /** The one thing to do about it. */
  action: { label: string; address: string };
}

const DAY_MS = 24 * 60 * 60 * 1000;
const RANK: Record<string, number> = { halted: 0, alert: 1, run: 2, "sign-in": 3 };

/** The most rows the list shows; the rest are one press away in the view the figure opens. */
export const ATTENTION_LIMIT = 6;

export const HALTED_DETAIL = "New orders are refused until it is resumed at the PC.";
export const SIGN_IN_DETAIL = "Its session ended. Sign in again at the PC.";

const accountAddress = (key: string) => `/live/accounts?account=${encodeURIComponent(key)}`;

export function haltedItem(account: Pick<LiveAccount, "key">): AttentionItem {
  return {
    id: `halted:${account.key}`,
    word: "Halted",
    icon: "halt",
    tone: "danger",
    title: account.key,
    detail: HALTED_DETAIL,
    action: { label: "Resume at PC", address: accountAddress(account.key) },
  };
}

export function signInItem(account: Pick<LiveAccount, "key">): AttentionItem {
  return {
    id: `sign-in:${account.key}`,
    word: "Sign in",
    icon: "key",
    tone: "warning",
    title: account.key,
    detail: SIGN_IN_DETAIL,
    action: { label: "Open", address: accountAddress(account.key) },
  };
}

/** The runs that failed in the last 24 hours. */
export function failedRuns(runs: readonly RecentRun[], now: Date): RecentRun[] {
  return runs.filter((run) => run.state === "failed" && now.getTime() - Date.parse(run.created) <= DAY_MS);
}

export function failedRunItem(run: RecentRun, now: Date): AttentionItem {
  return {
    id: `run:${run.id}`,
    word: "Failed",
    icon: "alert",
    tone: "warning",
    title: run.id,
    detail: run.alpha ? `${run.alpha}, ${formatAgo(run.created, now)}` : formatAgo(run.created, now),
    action: { label: "Open run", address: `/research/runs/${encodeURIComponent(run.id)}` },
  };
}

/** The unread critical alerts, but not the ones that say what a row above already says (the halt of an account listed). */
export function criticalAlerts(alerts: readonly Alert[], listed: ReadonlySet<string>): Alert[] {
  return alerts.filter((alert) => !alert.read && alert.severity === "critical" && !listed.has(alert.ref));
}

export function criticalItem(alert: Alert): AttentionItem {
  return {
    id: `alert:${alert.id}`,
    word: "Critical",
    icon: "alert",
    tone: "danger",
    title: alert.subject,
    detail: alert.message,
    action: { label: "Open", address: alert.link || "/alerts" },
  };
}

export function ordered(items: readonly AttentionItem[]): AttentionItem[] {
  const rank = (item: AttentionItem) => RANK[item.id.split(":")[0] ?? ""] ?? 9;
  return [...items].sort((a, b) => rank(a) - rank(b)).slice(0, ATTENTION_LIMIT);
}

export interface HomeSources {
  live: readonly LiveAccount[] | null | undefined;
  recent: readonly RecentRun[] | null | undefined;
  critical: readonly Alert[] | null | undefined;
}

/** Home's rows: the accounts halted, a critical alert, a failed run of the last day, the accounts that need to sign in. */
export function homeAttention({ live, recent, critical }: HomeSources, now: Date): AttentionItem[] {
  const accounts = live ?? [];
  const halted = accounts.filter((account) => account.status === "halted");
  const listed = new Set(halted.map((account) => account.key));
  return ordered([
    ...halted.map(haltedItem),
    ...criticalAlerts(critical ?? [], listed).map(criticalItem),
    ...failedRuns(recent ?? [], now).map((run) => failedRunItem(run, now)),
    ...accounts.filter((account) => account.status === "needs_auth").map(signInItem),
  ]);
}
