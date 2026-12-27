import type { ActivityAlert, ActivityItem, ActivityList, AgentEvent } from "../../../design/contract/activity";
import type { AlertKind } from "../../../design/contract/alerts";
import { ago } from "../../shared/__tests__/states";

// What the Activity of these tests holds: an alert of every kind the computer raises, and an event of every kind of an agent,
// each with the words and the address the computer gives it.

const alert = (id: string, kind: AlertKind, title: string, message: string, link: string, over: Partial<ActivityAlert> = {}): ActivityAlert => ({
  type: "alert",
  id,
  kind,
  severity: "info",
  title,
  message,
  link,
  details: {},
  at: ago(60),
  read: false,
  count: 1,
  ...over,
});

export const HALTED = alert("al_1046", "live_halted", "binance:main halted", "New orders are refused until someone resumes the account on the PC. Reason: halted from the PC.", "/connectors?account=binance:main", {
  severity: "critical",
  at: ago(19),
  details: { account: "binance:main", environment: "LIVE", reason: "halted from the PC." },
});
export const RUN_FAILED = alert("al_1045", "run_failed", "Optimization of pairs_vn failed", "After 41 s: dataset 'vn30_1m' not found.", "/runs/r_8f21c9", {
  severity: "warning",
  at: ago(45),
  details: { run_kind: "optimization", alpha: "pairs_vn", dataset: "vn30_1m", duration_ms: 41_000, total_return: null, sharpe_ratio: null, error: "dataset 'vn30_1m' not found" },
});

/** Every kind of alert, and the two that an agent's scheduled turn leaves. */
export const ALERTS: Record<string, ActivityAlert> = {
  live_halted: HALTED,
  paper_stopped: alert("al_1047", "paper_stopped", "Paper session p_406287ca stopped", "Stopped by its controls (cli) after 1204 bars; equity 8578.57.", "/paper", {
    at: ago(8),
    details: { session: "p_406287ca", alpha: "mom_demo", reason: "stopped", by: "cli", error: null, equity: 8578.57, bars: 1204 },
  }),
  paper_paused: alert("al_1044", "paper_paused", "Paper session p_91bb02aa paused itself", "3 alpha errors in a row; the last: division by zero. The session waits, paused.", "/paper", { severity: "warning", count: 2 }),
  needs_sign_in: alert("al_1043", "needs_sign_in", "okx:main needs a sign-in", "Its stored session expired. Sign in again on the PC: Accounts, okx:main.", "/connectors?account=okx:main", {
    severity: "warning",
    details: { account: "okx:main", environment: "SANDBOX", cause: "expired" },
  }),
  run_finished: alert("al_1042", "run_finished", "Backtest of mom_demo finished", "A backtest on vn30_1d took 12 s: total return +4.20%.", "/runs/r_77aa01", { read: true, at: ago(60 * 30) }),
  run_failed: RUN_FAILED,
  scheduled_order: alert("al_1041", "run_failed", "scout: a scheduled order was refused", "'connectors order' of bot scout did not go through in schedule morning. The error is LIVE_HALTED.", "/bots/schedules", {
    severity: "warning",
    details: { run_kind: "schedule", bot: "scout", schedule: "morning", code: "LIVE_HALTED", run: "9ab1" },
  }),
  scheduled_turn: alert("al_1040", "run_failed", "scout: a scheduled turn did not start", "The turn of bot scout in schedule morning did not start, so it did nothing. The error is BOT_BUSY.", "/bots/schedules", {
    severity: "warning",
    details: { run_kind: "schedule", bot: "scout", schedule: "morning", code: "BOT_BUSY" },
  }),
  live_session_waiting: alert("al_1033", "live_session_waiting", "binance-demo:main waits", "The venue has not answered since 10:00 UTC. Nothing is sent. The session goes on by itself when it answers, and ends after 24 hours.", "/connectors?account=binance-demo:main", {
    severity: "warning",
    details: { account: "binance-demo:main", session: "l_5b1f0c2e", reason: "VENUE", bar: "2026-12-06T09:00:00Z" },
  }),
  live_session_back: alert("al_1034", "live_session_back", "binance-demo:main trades again", "The session came back at 10:12 UTC. Bars that closed meanwhile were not traded.", "/connectors?account=binance-demo:main", {
    details: { account: "binance-demo:main", session: "l_5b1f0c2e", reason: "VENUE", bar: "2026-12-06T09:00:00Z" },
  }),
  live_session_stopped: alert("al_1035", "live_session_stopped", "binance-demo:main stopped", "The account is halted. Code LIVE_SESSION_HALTED. Start it again with vth live start binance-demo:main", "/connectors?account=binance-demo:main", {
    severity: "critical",
    details: { account: "binance-demo:main", session: "l_5b1f0c2e", code: "LIVE_SESSION_HALTED", bar: null },
  }),
  scheduled_command: alert("al_1038", "run_failed", "scout: a scheduled command failed", "The command of bot scout in schedule morning ended in error. The error is SCHEDULE_TIMEOUT. Read its run log on the PC.", "/bots/schedules", {
    severity: "warning",
    details: { run_kind: "schedule", bot: "scout", schedule: "morning", code: "SCHEDULE_TIMEOUT", run: "7c1e" },
  }),
  scheduled_run_cut: alert("al_1037", "run_failed", "scout: a scheduled run did not finish", "vth serve or the PC stopped before the run of bot scout in schedule morning ended. The run was cut off, or it had not begun yet. vth does not run it again: look at what it did before you run it yourself.", "/bots/schedules", {
    severity: "warning",
    details: { run_kind: "schedule", bot: "scout", schedule: "morning", code: "SCHEDULE_INTERRUPTED", run: "7c1f" },
  }),
  scheduled_code: alert("al_1036", "needs_sign_in", "okx needs your code", "The scheduled sign-in of okx:main waits for your one-time code. Open the account on the PC and enter it; orders are refused until then.", "/connectors?account=okx:main", {
    severity: "warning",
    details: { account: "okx:main", environment: "SANDBOX", cause: "required", run: "7c20" },
  }),
  examples_done: alert("al_1039", "examples_done", "Examples ready", "18 of 18 steps done.", "/", { read: true, at: ago(60 * 24 * 5), details: { done: 18, failed: 0, skipped: 0 } }),
};

export const event = (id: string, kind: AgentEvent["kind"], title: string, over: Partial<AgentEvent> = {}): AgentEvent => ({
  type: "agent",
  id,
  kind,
  agent_id: "scout",
  agent: "Scout",
  session: "s_scout",
  schedule: null,
  skill: null,
  title,
  at: ago(12),
  read: false,
  count: 1,
  asks: false,
  ...over,
});

export const QUESTION = event("ev_31", "confirm", "Researcher needs your confirmation", { agent: "Researcher", session: "s_ask", asks: true });

/** Every kind of an agent's event, of a chat and of a schedule. */
export const EVENTS: Record<string, AgentEvent> = {
  confirm: QUESTION,
  share: event("ev_30", "share", "Scout asks to share a skill", { skill: { name: "weekly-fee-check", action: "add" }, at: ago(70) }),
  failed: event("ev_29", "failed", "Backtester failed", { agent_id: "backtester", agent: "Backtester", session: "s_back", at: ago(90) }),
  failed_run: event("ev_28", "failed", "Scout: a scheduled run failed", { session: null, schedule: "morning", at: ago(100) }),
  finished: event("ev_27", "finished", "Scout finished", { read: true, at: ago(60 * 27) }),
  finished_run: event("ev_26", "finished", "Scout: a scheduled run finished", { session: null, schedule: "morning", read: true, at: ago(60 * 26) }),
};

export const listOf = (items: ActivityItem[], over: Partial<ActivityList> = {}): ActivityList => ({
  unread: items.filter((item) => !item.read).length,
  total: items.length,
  items: [...items].sort((a, b) => b.at.localeCompare(a.at)),
  alertsOnly: false,
  ...over,
});

export const READY = listOf([...Object.values(ALERTS), ...Object.values(EVENTS)]);
