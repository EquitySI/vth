/**
 * The reads of Home (Spec 16 section 18.3, Spec 30 section 6.10.2), each its own call to the paired PC so that one
 * that fails never empties the others: the accounts (`connectors accounts`), paper (`paper status`) and the five
 * latest runs (`runs list --page-size 5`). The answers take the shapes of the design's contract (`LiveAccount`,
 * `PaperSummary`, `RecentRun`); a failure rejects with an `ApiError`, which the screen shows verbatim.
 *
 * The alerts' counts are not read here: the app polls them once (`AlertCountsProvider`).
 */
import { ApiError, type ErrorView } from "../design/contract/common";
import type { LiveAccount, PaperSummary, RecentRun } from "../design/contract/overview";
import { argv } from "./argv";
import { CommandError, RemoteError, unwrap } from "./errors";
import type { Envelope, Transport } from "./transport";
import type { ConnectorAccount, ConnectorAccounts, PaperStatus, Run, RunsPage } from "./types";

export const HOME_RUNS = 5;

export interface HomeApi {
  live(signal?: AbortSignal): Promise<LiveAccount[]>;
  paper(signal?: AbortSignal): Promise<PaperSummary>;
  recentRuns(signal?: AbortSignal): Promise<RecentRun[]>;
}

const RETRYABLE = new Set(["NETWORK", "TIMEOUT", "SERVER", "TOO_MANY_CALLS"]);

/** The error of a call as the screen shows it: the CLI's message and problems verbatim, and the command's path. */
export function errorViewOf(error: unknown, args: readonly string[]): ErrorView {
  const command = args.filter((part) => !part.startsWith("-")).slice(0, 2).join(" ") || null;
  if (error instanceof CommandError) {
    return {
      code: error.code,
      message: error.message,
      problems: error.problems.map((message) => ({ field: "", message })),
      retryable: false,
      command,
    };
  }
  if (error instanceof RemoteError) {
    return { code: error.kind, message: error.message, problems: [], retryable: RETRYABLE.has(error.kind), command };
  }
  return { code: "NETWORK", message: "Cannot reach the PC.", problems: [], retryable: true, command };
}

async function read<T>(transport: Transport, args: string[], signal: AbortSignal | undefined): Promise<T> {
  try {
    const envelope = await transport.run(args, signal ? { signal } : undefined);
    return unwrap<T>(envelope as Envelope<T>);
  } catch (error) {
    throw error instanceof ApiError ? error : new ApiError(errorViewOf(error, args));
  }
}

/** An account as Home counts it: halted first, then one that needs the person to sign in on the PC (no session, or a
 * step pending), then one that trades (live orders enabled) and one that is ready. */
export function liveAccountOf(account: ConnectorAccount): LiveAccount {
  const signedIn = Boolean(account.session?.present || account.authenticated_at) && !account.pending;
  const status: LiveAccount["status"] = account.halted ? "halted" : !signedIn ? "needs_auth" : account.live_enabled ? "live" : "ready";
  return { key: account.key, environment: account.environment, status };
}

const PAPER_STATES = new Set<PaperSummary["state"]>(["running", "paused", "stopped"]);

const NO_PAPER: PaperSummary = { state: "none", session_id: null, equity: null, drawdown: null, last_bar: null, alpha: null, curve: null };

export function paperSummaryOf(status: PaperStatus): PaperSummary {
  if (!status.session || !PAPER_STATES.has(status.control_state)) {
    return NO_PAPER;
  }
  return {
    state: status.control_state,
    session_id: status.session.id,
    equity: status.equity,
    drawdown: status.drawdown,
    last_bar: status.last_bar,
    alpha: status.session.alpha,
    // The curve is a table of its own (`paper table equity`); Home does not draw it.
    curve: null,
  };
}

function metric(run: Run, key: string): number | null {
  const value = run.metrics?.[key];
  return typeof value === "number" ? value : null;
}

export function recentRunOf(run: Run): RecentRun {
  return {
    id: run.id,
    kind: run.kind,
    alpha: run.alpha,
    state: run.state,
    created: run.created,
    total_return: metric(run, "total_return"),
    sharpe_ratio: metric(run, "sharpe_ratio"),
    max_drawdown: metric(run, "max_drawdown"),
    fee_rate: metric(run, "fee_rate"),
    turnover: metric(run, "turnover"),
    win_rate: metric(run, "win_rate"),
    round_trips: metric(run, "round_trips"),
  };
}

export function createHomeApi(transport: Transport): HomeApi {
  return {
    async live(signal) {
      const data = await read<ConnectorAccounts>(transport, argv.connectorsAccounts(), signal);
      return data.accounts.map(liveAccountOf);
    },
    async paper(signal) {
      const args = argv.paperStatus();
      try {
        return paperSummaryOf(await read<PaperStatus>(transport, args, signal));
      } catch (error) {
        // No paper session on the PC is an answer, not a failure.
        if (error instanceof ApiError && error.view.code === "PAPER_ERROR") {
          return NO_PAPER;
        }
        throw error;
      }
    },
    async recentRuns(signal) {
      const data = await read<RunsPage>(transport, argv.runsList({ pageSize: HOME_RUNS }), signal);
      return data.items.slice(0, HOME_RUNS).map(recentRunOf);
    },
  };
}
