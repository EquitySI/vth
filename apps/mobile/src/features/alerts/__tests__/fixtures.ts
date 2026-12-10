import type { Alert, AlertKind, AlertsCounts, AlertsList, Severity } from "../../../api/types";

// Synthetic alerts for the tests: the example of Spec 30 section 14.4, one morning on one PC. The
// times are computed from a fixed "now" and every builder returns the same rows on each call.

export const NOW = "2026-12-06T10:03:40Z";

/** The time `minutes` before NOW, as the PC writes it. */
export function ago(minutes: number): string {
  return new Date(Date.parse(NOW) - minutes * 60_000).toISOString().replace(".000Z", "Z");
}

interface Spec {
  seq: number;
  kind: AlertKind;
  severity: Severity;
  subject: string;
  message: string;
  minutes: number;
  read?: boolean;
  readMinutes?: number;
  count?: number;
  ref: string;
  link: string;
  details: Alert["details"];
}

/** One unread info alert with the given sequence number; override what a test needs. */
export function alert(seq: number, overrides: Partial<Alert> = {}): Alert {
  return {
    id: `al_${seq}`,
    kind: "run_finished",
    severity: "info",
    subject: `Run r_${seq} finished`,
    message: "A backtest took 1m 12s.",
    time: ago(5),
    read: false,
    read_at: null,
    count: 1,
    ref: `r_${seq}`,
    link: `/runs/r_${seq}`,
    details: {},
    ...overrides,
  };
}

function alertOf(spec: Spec): Alert {
  const read = spec.read ?? false;
  return {
    id: `al_${spec.seq}`,
    kind: spec.kind,
    severity: spec.severity,
    subject: spec.subject,
    message: spec.message,
    time: ago(spec.minutes),
    read,
    read_at: read ? ago(spec.readMinutes ?? Math.max(spec.minutes - 5, 0)) : null,
    count: spec.count ?? 1,
    ref: spec.ref,
    link: spec.link,
    details: spec.details,
  };
}

/** Eight alerts, five unread, the worst `critical`, the newest `al_1047` (Spec 30 section 14.7). The ids
 * skip al_1040 and al_1041: they were replaced by al_1044. */
export function readyAlerts(): Alert[] {
  return [
    alertOf({
      seq: 1047,
      kind: "paper_stopped",
      severity: "info",
      subject: "Paper session p_406287ca stopped",
      message: "Stopped by its controls (cli) after 1204 bars; equity 8578.57.",
      minutes: 1,
      ref: "p_406287ca",
      link: "/paper",
      details: { session: "p_406287ca", alpha: "mom_demo", reason: "stopped", by: "cli", error: null, equity: 8578.57, bars: 1204 },
    }),
    alertOf({
      seq: 1046,
      kind: "live_halted",
      severity: "critical",
      subject: "binance:main halted",
      message: "New orders are refused until someone resumes the account on the PC. Reason: halted from work phone.",
      minutes: 19,
      ref: "binance:main",
      link: "/connectors?account=binance:main",
      details: { account: "binance:main", environment: "LIVE", reason: "halted from work phone" },
    }),
    alertOf({
      seq: 1045,
      kind: "run_failed",
      severity: "warning",
      subject: "Optimization of rev_demo failed",
      message: "After 12 s: dataset 'binance_spot_1m' not found.",
      minutes: 40,
      ref: "r_2b7f0a41",
      link: "/runs/r_2b7f0a41",
      details: {
        run_kind: "optimization",
        alpha: "rev_demo",
        dataset: "binance_spot_1m",
        duration_ms: 12400,
        total_return: null,
        sharpe_ratio: null,
        error: "dataset 'binance_spot_1m' not found",
      },
    }),
    alertOf({
      seq: 1044,
      kind: "run_finished",
      severity: "info",
      subject: "3 runs of rev_demo finished",
      message: "The newest, a backtest on binance_spot_1m, took 2m 41s: total return +9.21%.",
      minutes: 48,
      count: 3,
      ref: "r_5a0b9c12",
      link: "/runs/r_5a0b9c12",
      details: {
        run_kind: "backtest",
        alpha: "rev_demo",
        dataset: "binance_spot_1m",
        duration_ms: 161000,
        total_return: 0.0921,
        sharpe_ratio: null,
        error: null,
      },
    }),
    alertOf({
      seq: 1043,
      kind: "paper_paused",
      severity: "warning",
      subject: "Paper session p_406287ca paused itself",
      message: "3 alpha errors in a row; the last: name 'lookbak' is not defined. The session waits, paused.",
      minutes: 55,
      ref: "p_406287ca",
      link: "/paper",
      details: { session: "p_406287ca", alpha: "mom_demo", errors: 3, last_error: "name 'lookbak' is not defined" },
    }),
    alertOf({
      seq: 1042,
      kind: "needs_sign_in",
      severity: "warning",
      subject: "okx-sandbox:demo needs a sign-in",
      message: "Its stored session expired. Sign in again on the PC: Accounts, okx-sandbox:demo.",
      minutes: 80,
      read: true,
      readMinutes: 68,
      ref: "okx-sandbox:demo",
      link: "/connectors?account=okx-sandbox:demo",
      details: { account: "okx-sandbox:demo", environment: "SANDBOX", cause: "expired" },
    }),
    alertOf({
      seq: 1039,
      kind: "paper_stopped",
      severity: "critical",
      subject: "Paper session p_1b9e3d70 stopped on an error",
      message: "The paper loop ended on an error: the live feed timed out after 30 s. Start the session again on the PC.",
      minutes: 105,
      read: true,
      readMinutes: 100,
      ref: "p_1b9e3d70",
      link: "/paper",
      details: { session: "p_1b9e3d70", alpha: "demo_trend", reason: "error", by: null, error: "the live feed timed out after 30 s", equity: 10112.4, bars: 311 },
    }),
    alertOf({
      seq: 1038,
      kind: "examples_done",
      severity: "warning",
      subject: "Examples ready, 1 step failed",
      message:
        "13 of 14 steps done; failed: create the bot demo-backtester (no bot template 'backtester'). Run the failed steps again from Overview on the PC.",
      minutes: 117,
      read: true,
      readMinutes: 110,
      ref: "examples",
      link: "/",
      details: { done: 13, failed: 1, skipped: 0 },
    }),
  ];
}

const RANK: Record<Severity, number> = { info: 0, warning: 1, critical: 2 };

/** The badge's answer for a list: the unread count, the worst severity among them, the newest id. */
export function countsOf(alerts: readonly Alert[]): AlertsCounts {
  const unread = alerts.filter((a) => !a.read);
  const worst = unread.reduce<Severity | null>((top, a) => (top === null || RANK[a.severity] > RANK[top] ? a.severity : top), null);
  return { unread: unread.length, worst, newest: alerts[0]?.id ?? null };
}

/** An `alerts list` answer for the rows the PC holds (newest first). As on the PC, `total` counts the
 * alerts that match the filter (`--unread`) and ignores `--before`, which only pages. */
export function listOf(rows: Alert[], options: { unread?: boolean; limit?: number; before?: string | null } = {}): AlertsList {
  const matching = options.unread ? rows.filter((a) => !a.read) : rows;
  let older = matching;
  if (options.before) {
    const seq = Number(options.before.replace("al_", ""));
    older = matching.filter((a) => Number(a.id.replace("al_", "")) < seq);
  }
  const items = older.slice(0, options.limit ?? 50);
  return {
    ...countsOf(rows),
    total: matching.length,
    next: items.length > 0 && older.length > items.length ? (items[items.length - 1]?.id ?? null) : null,
    items,
  };
}

/** Every alert read: the list is full and the badge is hidden. */
export function readAlerts(): Alert[] {
  return readyAlerts().map((a) => ({ ...a, read: true, read_at: a.read_at ?? a.time }));
}

/** 240 alerts, 124 unread, newest first (`al_1500`), a link the app cannot open on the sixth. */
export function largeAlerts(): Alert[] {
  return Array.from({ length: 240 }, (_, index) =>
    alertOf({
      seq: 1500 - index,
      kind: "run_finished",
      severity: "info",
      subject: `Run r_${1500 - index} finished`,
      message: "A backtest took 1m 12s.",
      minutes: 3 + index * 37,
      read: index >= 124,
      count: index % 11 === 0 ? 2 + (index % 5) : 1,
      ref: `r_${1500 - index}`,
      link: index === 5 ? "/files/EXAMPLES.md" : `/runs/r_${1500 - index}`,
      details: { reason: "test" },
    }),
  );
}

/** The alert that arrives while a screen is open: a backtest finished. */
export function newAlert(newestSeq: number): Alert {
  return alertOf({
    seq: newestSeq + 1,
    kind: "run_finished",
    severity: "info",
    subject: "pairs_demo finished",
    message: "A backtest on binance_spot_1m took 1m 12s: total return +3.10%.",
    minutes: 0,
    ref: "r_3d4e5f60",
    link: "/runs/r_3d4e5f60",
    details: { run_kind: "backtest", alpha: "pairs_demo", dataset: "binance_spot_1m", duration_ms: 72000, total_return: 0.031, sharpe_ratio: null, error: null },
  });
}
