import type { IsoTime } from "./common";
import type { MetricsLine } from "./runs";
import type { PaperStrategy } from "./strategies";

// The data of Paper (Spec 16 section 18.17, S-17; real output in Spec 30 section 6.10.8). Field names and
// types are the schemas'. Paper is the simulated account: numbers are JSON numbers there, not strings.

export type ControlState = "running" | "paused" | "stopped";
/** A control the person sent that `control_state` has not shown yet. */
export type PendingControl = "pause" | "resume" | "stop" | "stop_flatten";
/** What a button sends: the four controls of `paper pause`, `resume`, `stop` and `stop --flatten`. */
export type PaperControl = PendingControl;

export interface PaperSession {
  id: string;
  started_at: IsoTime;
  // For a session of a strategy version the design puts "NAME@V" here.
  alpha: string;
  /** The version the session runs (Spec 16 section 18.17); null for an alpha's session. */
  strategy: PaperStrategy["strategy"];
  profile: string;
  feed: string;
  /** "1m" or "1d": the length of a bar. */
  interval: string;
  max_order_value: number | null;
  max_orders_per_bar: number | null;
}

export interface PaperPosition {
  symbol: string;
  qty: number;
  avg_price: number;
  market_value: number | null;
}

export interface PaperEvent {
  at: IsoTime;
  code: string;
  details: Record<string, unknown>;
}

export interface PaperStatus {
  session: PaperSession | null;
  control_state: ControlState;
  flatten_on_stop: boolean;
  stop_file: boolean;
  last_bar: IsoTime | null;
  equity: number | null;
  cash: number | null;
  /** A fraction at or below 0: -0.1709 is 17.09 % under the peak. */
  drawdown: number | null;
  /** The metrics line over the session so far (Spec 16 sections 17.5 and 18.17); null before its first bar. */
  metrics: MetricsLine | null;
  // GAP: the currency of the equity, named by the value under the pointer (Spec 16 section 17.4); `paper status`
  // has none.
  currency?: string | null | undefined;
  /** Each member's figures over the session; none for an alpha's session. */
  members: PaperStrategy["members"];
  /** Netting, costs and limits (Spec 40 section 6): with the contributions it adds up to the total return. */
  residual: PaperStrategy["residual"];
  positions: PaperPosition[];
  counts: { bars: number; fills: number; decisions: number };
  events: PaperEvent[];
}

export type PaperTableName = "equity" | "fills" | "decisions" | "events";

/** `paper table`: columns of equal length, oldest row first. */
export interface PaperTable {
  name: PaperTableName;
  columns: Record<string, (string | number | null)[]>;
}

export interface PaperView {
  status: PaperStatus;
  /** The table of the tab that is open (fills or decisions), as many rows as `--limit` asked for. */
  table: PaperTable | null;
  /** GAP: Spec 16 section 18.17 carries one table. The equity chart is its own call in Spec 30 section
   * 6.10.8 (`paper table --limit 300 -- equity`); the contract returns it with the view so one load fills the screen. */
  equity: PaperTable | null;
  pending_control: PendingControl | null;
}

export interface PaperQuery {
  table: "fills" | "decisions";
  /** Rows of the table to read (`--limit`). */
  limit: number;
}

/** The screen polls `view` every 5 s (every 3 s on the app) while it is open; there is no push. */
export interface PaperApi {
  /** `paper status`, the table of the open tab and the equity chart. With no session `status.session` is null: the
   * client turns the `PAPER_ERROR` of `paper status` into that, so the screen shows its empty state. */
  view: (query: PaperQuery, signal?: AbortSignal) => Promise<PaperView>;
  /** `paper pause`, `resume`, `stop` or `stop --flatten`: the answer is the status with `pending_control` set. */
  control: (control: PaperControl, query: PaperQuery, signal?: AbortSignal) => Promise<PaperView>;
}
