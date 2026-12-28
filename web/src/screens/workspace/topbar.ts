import type { LiveAccount } from "../../design/contract/overview";
import type { ShellView } from "../../design/contract/workspace";
import type { Tone, ViewLink } from "../../design/primitives";
import { formatCount } from "../shared/format";

// What the top bar says of the PC: the jobs, the paper session, the accounts that trade. A source that
// failed shows "-" with its reason; nothing is invented.

export function jobsButton(data: ShellView | null, failed: string | undefined): { label: string; value: string | undefined } {
  if (failed) {
    return { label: `Jobs -, not available: ${failed}`, value: "-" };
  }
  if (!data) {
    return { label: "Jobs, checking", value: undefined };
  }
  const { running, queued } = data.jobs;
  const total = running + queued;
  return total === 0
    ? { label: "Jobs, none running", value: undefined }
    : { label: `Jobs ${total}: ${running} running${queued ? `, ${queued} queued` : ""}`, value: String(total) };
}

export interface PaperState {
  text: string;
  /** What a narrow bar keeps beside the icon, so the state is never a colour alone. */
  short: string;
  tone: Tone | undefined;
  title: string;
}

export function paperState(data: ShellView | null, failed: string | undefined): PaperState | null {
  if (failed) {
    return { text: "Paper -", short: "-", tone: "warning", title: `Paper -, not available: ${failed}` };
  }
  if (!data || data.paper.state === "none") {
    return null;
  }
  const { state } = data.paper;
  const text = `Paper ${state}`;
  return { text, short: state, tone: state === "running" ? "success" : state === "paused" ? "warning" : undefined, title: text };
}

export const trading = (accounts: readonly LiveAccount[]): LiveAccount[] => accounts.filter((account) => account.status === "live");

/** What trades, in words. Only an account with real money is called live: a sandbox account trades test money. */
export function tradingText(accounts: readonly LiveAccount[]): string {
  const [only, ...rest] = accounts;
  const live = accounts.every((account) => account.environment === "LIVE");
  if (only && rest.length === 0) {
    return live ? `${only.key} live` : `${only.key} trading, sandbox`;
  }
  return live ? `${accounts.length} live` : `${accounts.length} trading`;
}

/** The count beside a view of the top bar: unread alerts, accounts to sign in to, a pairing code on show. */
export function viewCount(view: string, data: ShellView | null): ViewLink["count"] {
  if (!data) {
    return undefined;
  }
  if (view === "alerts" && data.alerts.unread > 0) {
    const worst = data.alerts.worst;
    return {
      label: data.alerts.unread > 99 ? "99+" : formatCount(data.alerts.unread),
      hint: worst ? `unread, worst ${worst}` : "unread",
      tone: worst === "critical" ? "danger" : worst === "warning" ? "warning" : "info",
    };
  }
  if (view === "accounts" && data.live.needs_auth > 0) {
    return { label: String(data.live.needs_auth), hint: "needs sign-in", tone: "warning" };
  }
  if (view === "devices" && data.remote.pending_codes > 0) {
    return { label: String(data.remote.pending_codes), hint: "pairing code shown", tone: "info" };
  }
  return undefined;
}
