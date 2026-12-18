import type { ErrorView, IsoTime } from "./common";
import type { Environment, MetricsBlock } from "./strategies";

// The account's Run slot (UX-07 slice D2): ONE slot per account, with a source of Alpha, Strategy or Portfolio.
// GAP: nothing here exists in the engine yet. Today an account runs a strategy version by a gated assign, and a
// single alpha is a strategy of one member that the person never sees. The design draws the slot over that:
// choosing an alpha creates its one-member strategy out of sight, and a portfolio has no backend route (Later).

export type RunSource = "alpha" | "strategy" | "portfolio";
export type RunMode = "paper" | "live";

export type RunGateName = "reproduce" | "paper" | "bars" | "sandbox" | "holdout";

/** One thing a gate counts: "9 of 14 days". */
export interface RunGatePart {
  unit: "days" | "bars" | "fills";
  done: number;
  total: number;
}

/** Evidence of one gate for one alpha or strategy version on one account (Spec 40 section 10.3, as the assign reads it). */
export interface RunGate {
  gate: RunGateName;
  ok: boolean;
  /** What it counts; none for Reproduce and the holdout look, which are done or not. */
  parts: RunGatePart[];
  /** The day it passed; null while it has not. */
  passed_on: string | null;
  /** The reason in words while it has not passed. */
  missing: string | null;
}

/** What an assignment records (Spec 40 section 11.5): the gates, the preview, who and when. */
export interface RunRecord {
  preview_id: string;
  by: string;
  at: IsoTime;
  gates_passed: number;
  gates_total: number;
  /** The direct path (`live run --alpha`) skips the gates. GAP: the app does not offer it in a normal flow. */
  no_gates: boolean;
}

export interface RunSignal {
  at: IsoTime;
  /** "BUY BTCUSDT, target +0.42". */
  text: string;
}

/** What runs on the account now. */
export interface RunSlot {
  account: string;
  source: RunSource;
  name: string;
  /** The alpha's version, or the strategy's. */
  version: number;
  /** The alphas a strategy combines; 1 for an alpha, which is a strategy of one member out of sight. */
  members: number;
  /** The names of the first members of a strategy, for the page. */
  member_names: string[];
  /** The target symbols: an alpha on futures has exactly one. */
  symbols: string[];
  mode: RunMode;
  since: IsoTime;
  last_signal: RunSignal | null;
  record: RunRecord;
  gates: RunGate[];
  /** There is an earlier thing to roll back to. */
  can_roll_back: boolean;
  /** GAP: a portfolio has no backend route: the slot is only drawn, with this set. */
  later: boolean;
}

/** Where a pick may trade, from the alpha's Setup. */
export interface RunTargets {
  /** "fixed": the alpha names its symbols; "pick": one symbol is chosen here (a futures target). */
  mode: "fixed" | "pick";
  symbols: string[];
  /** GAP: a Binance futures target is not in today's code: drawn as an example. */
  futures: boolean;
}

/** One result of the picker: an alpha or a strategy with its latest metrics row. */
export interface RunChoice {
  source: "alpha" | "strategy";
  name: string;
  version: number;
  description: string;
  members: number;
  /** The latest out-of-sample row. */
  metrics: Pick<MetricsBlock, "sharpe_ratio" | "total_return" | "max_drawdown" | "win_rate">;
  targets: RunTargets;
  /** A Returns-view strategy has no profile: it cannot run on an account. */
  research_only: boolean;
  /** The gates of this pick on this account. */
  gates: RunGate[];
}

/** What the flow reads about the account: its limits and balance. */
export interface RunAccount {
  key: string;
  environment: Environment;
  halted: boolean;
  currency: string;
  cash: string;
  buying_power: string;
  /** "Order 500 USDT", "Day 5,000 USDT, 20 orders". */
  limits: string[];
}

export interface RunAssignRequest {
  source: RunSource;
  name: string;
  version: number;
  symbols: string[];
  mode: RunMode;
  /** The direct path: skips the gates. */
  no_gates: boolean;
}

export interface RunSlotApi {
  /** Null: nothing runs on the account. */
  slot: (account: string, signal?: AbortSignal) => Promise<RunSlot | null>;
  /** The alphas or the strategies matching the words, each with its gates on the account. */
  choices: (account: string, source: "alpha" | "strategy", query: string, signal?: AbortSignal) => Promise<RunChoice[]>;
  /** A gated assign; refused with `STRATEGY_GATE` and the reason when a gate has not passed. */
  assign: (account: string, request: RunAssignRequest, signal?: AbortSignal) => Promise<RunSlot>;
  stop: (account: string, signal?: AbortSignal) => Promise<void>;
  /** A signal the slot receives while the page is open. */
  subscribe: (account: string, onSignal: (signal: RunSignal) => void) => () => void;
}

/** What the change dialog holds when it ends badly: the message is shown verbatim. */
export interface RunFailure {
  error: ErrorView;
}
