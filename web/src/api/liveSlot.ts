/** `live slot ACCOUNT [--choices alpha|strategy] [--query TEXT]` (`vt.live.slot.v1`): what runs on an account, the change
 *  waiting for its bar, the sources and, with `--choices`, the alphas or strategies that could run, each with its gates as
 *  numbers. It only reads. A change goes through `strategies assign` (preview, then `--confirm`), a stop through
 *  `strategies unassign`: `change.no_gates` is always false and no option skips a gate. */
import { run } from "./cli";
import type { Environment, RunMode } from "../design/contract/strategies";

export type SlotSource = "alpha" | "strategy";
export type SlotGateName = "reproduce" | "paper" | "bars" | "sandbox" | "holdout";

/** One thing a gate counts: 9 of 14 days. */
export interface SlotGatePart {
  unit: "days" | "bars" | "fills";
  done: number;
  total: number;
}

/** A gate of Spec 40 section 10.3 as the run slot reads it: Reproduce and Holdout have no parts, they pass or not. */
export interface SlotGate {
  gate: SlotGateName;
  ok: boolean;
  parts: SlotGatePart[];
  passed_on: string | null;
  missing: string | null;
}

/** What the assignment of the running version recorded; null when no record of it was found. */
export interface SlotRecord {
  preview_id: string;
  by: string;
  at: string;
  gates_passed: number;
  gates_total: number;
  no_gates: false;
}

/** What runs on the account. An alpha runs as a saved strategy of one member: `name` is the alpha, `strategy` the version. */
export interface SlotRun {
  account: string;
  /** "portfolio" only with `later`: the engine has none to run yet. */
  source: SlotSource | "portfolio";
  name: string;
  /** "NAME@V" of the version that runs. */
  strategy: string;
  version: number;
  members: number;
  member_names: string[];
  /** The symbols of the last decided bar; empty before the first one. */
  symbols: string[];
  /** The account's own environment in the engine's words: "paper" is a sandbox account, whose orders go to the venue's sandbox. */
  mode: "live" | "paper";
  /** What a person chose: Paper sends no order. Absent from a vth without the choice. */
  run_mode?: RunMode;
  /** The chosen symbols; null: every symbol of the version. */
  picked?: string[] | null;
  since: string;
  last_signal: { at: string; text: string } | null;
  record: SlotRecord | null;
  gates: SlotGate[];
  can_roll_back: boolean;
  /** Drawn for later: it cannot run or change today. */
  later: boolean;
}

/** One alpha or strategy the account could run, with its gates on this account. `assign` is the "NAME@V" a change
 *  sends; null for an alpha no saved strategy of one member holds yet (it cannot be chosen). */
export interface SlotChoice {
  source: SlotSource;
  name: string;
  version: number | null;
  strategy: string | null;
  assign: string | null;
  description: string;
  members: number;
  metrics: { sharpe_ratio: number | null; total_return: number | null; max_drawdown: number | null; win_rate: number | null };
  targets: { mode: "fixed" | "pick"; symbols: string[]; futures: boolean };
  research_only: boolean;
  gates: SlotGate[];
}

export interface SlotSourceRow {
  source: SlotSource | "portfolio";
  available: boolean;
  later: boolean;
  reason: string | null;
}

export interface SlotPending {
  strategy: string | null;
  version: number | null;
  effective_from: string;
  /** Null for the stop. */
  run_mode?: RunMode | null;
  picked?: string[] | null;
}

/** Paper or Live on this account; `reason` says why it is not available. */
export interface SlotMode {
  mode: RunMode;
  available: boolean;
  reason: string | null;
}

export interface LiveSlot {
  account: string;
  environment: Environment;
  halted: boolean;
  slot: SlotRun | null;
  /** A change confirmed for a later bar; `strategy` null: the stop. */
  pending: SlotPending | null;
  sources: SlotSourceRow[];
  /** What the account allows; the gates of a pick are with its choice. Absent from a vth without the choice. */
  modes?: SlotMode[];
  source: SlotSource | null;
  choices: SlotChoice[];
  change: { assign: string; stop: string; no_gates: false };
}

/** `live slot ACCOUNT`, with the choices of `source` whose name holds `query` when a source is given. */
export const liveSlot = (account: string, source: SlotSource | null = null, query = "") =>
  run<LiveSlot>(["live", "slot", account, ...(source ? ["--choices", source] : []), ...(source && query.trim() ? ["--query", query.trim()] : [])]);
