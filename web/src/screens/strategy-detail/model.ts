import type { ErrorView } from "../../design/contract/common";
import type {
  FitCandidate,
  FitData,
  Stage,
  StrategyAccount,
  StrategyDiff,
  StrategyFit,
  StrategyJob,
  StrategyJobEvent,
  StrategyShow,
  StrategyVersion,
  WeightMethod,
} from "../../design/contract/strategies";
import { formatCount, formatPercent, formatRatio, plural } from "../shared/format";
import { dayText, membersText, methodName, outcomeText, versionName } from "../strategy-shared/words";

// What the detail of a strategy (Spec 16 section 18.38) says, as pure functions: the header line, the members
// and candidates, Compare, the stages, the accounts that can run it, and the one job it runs at a time.

/** "binance spot, 1d", or the bar size of a dataset with no venue. */
export function venueText(data: Pick<FitData, "venue" | "interval">): string {
  return data.venue ? `${data.venue.source} ${data.venue.market}, ${data.interval}` : data.interval;
}

/** "5 members, risk parity, binance_spot_1d (binance spot, 1d), fitted to 30 Nov 2026, refit due 1 Feb 2027" */
export function headerLine(version: StrategyVersion): string {
  return [
    membersText(version.members.length),
    methodName(version.settings.weights.method),
    `${version.data.dataset} (${venueText(version.data)})`,
    `fitted to ${dayText(version.data.as_of)}`,
    `refit due ${dayText(version.windows.refit_due)}`,
  ].join(", ");
}

export const madeBy = (refitOf: number | null) => (refitOf === null ? "New fit" : `Refit of @${refitOf}`);

export interface RunPlace {
  /** An account or a paper session. */
  name: string;
  /** What it is, in words: "Live", "Sandbox, pending" or "Paper session". */
  kind: string;
}

/** Where a version runs now: accounts first, then the paper sessions that have not stopped. */
export function runningOn(show: StrategyShow, version: number): RunPlace[] {
  return [
    ...show.accounts
      .filter((account) => account.version === version)
      .map((account) => ({
        name: account.account,
        kind: `${account.environment === "LIVE" ? "Live" : "Sandbox"}${account.state === "pending" ? ", pending" : ""}`,
      })),
    ...show.paper.filter((session) => session.version === version && session.state !== "stopped").map((session) => ({ name: session.session, kind: "Paper session" })),
  ];
}

// ------------------------------------------------------------------------------------- members and candidates

export interface CandidateRow {
  alpha: string;
  member: boolean;
  outcome: StrategyVersion["candidates"][number]["next"];
  outcomeText: string;
  /** The next weight; null for a candidate that is not a member. */
  weight: number | null;
  folds: number;
  source_hash: string;
  params: string;
  first_saved: string | null;
}

export function paramsText(params: Record<string, unknown>): string {
  const entries = Object.entries(params);
  return entries.length === 0 ? "Defaults" : entries.map(([key, value]) => `${key} ${String(value)}`).join(", ");
}

/** Every candidate of a version, the members first, each group by name. */
export function candidateRows(version: StrategyVersion, fit: StrategyFit): CandidateRow[] {
  const fitted = new Map<string, FitCandidate>(fit.candidates.map((candidate) => [candidate.alpha, candidate]));
  const members = new Map(version.members.map((member) => [member.alpha, member]));
  return version.candidates
    .map((candidate): CandidateRow => {
      const member = members.get(candidate.alpha);
      const detail = fitted.get(candidate.alpha);
      return {
        alpha: candidate.alpha,
        member: member !== undefined,
        outcome: candidate.next,
        outcomeText: outcomeText(
          { alpha: candidate.alpha, next: candidate.next, duplicate_of: detail?.duplicate_of ?? null, days: detail?.days ?? 0 },
          { correlation: fit.correlation, minDays: version.settings.correlation.min_days },
        ),
        weight: member?.weight ?? null,
        folds: candidate.folds_selected,
        source_hash: candidate.source_hash,
        params: paramsText(member?.params ?? detail?.params ?? {}),
        first_saved: member?.first_saved ?? detail?.first_saved ?? null,
      };
    })
    .sort((a, b) => Number(b.member) - Number(a.member) || a.alpha.localeCompare(b.alpha));
}

// ------------------------------------------------------------------------------------------------- Compare

/** The two versions of Compare, the older first. */
export function comparePair(name: string, shown: number, other: number): [string, string] {
  return [versionName(name, Math.min(shown, other)), versionName(name, Math.max(shown, other))];
}

export type MemberChange = "Added" | "Removed" | "Reweighted" | "Source changed" | "Unchanged";

export interface MemberDiffRow {
  alpha: string;
  change: MemberChange;
  a: StrategyDiff["members"][number]["a"];
  b: StrategyDiff["members"][number]["b"];
}

export function memberChange({ a, b }: StrategyDiff["members"][number]): MemberChange {
  if (!a) {
    return "Added";
  }
  if (!b) {
    return "Removed";
  }
  if (a.source_hash !== b.source_hash) {
    return "Source changed";
  }
  return a.weight === b.weight ? "Unchanged" : "Reweighted";
}

const ORDER: readonly MemberChange[] = ["Added", "Removed", "Source changed", "Reweighted", "Unchanged"];

export function memberDiffRows(diff: StrategyDiff): MemberDiffRow[] {
  return diff.members
    .map((member) => ({ ...member, change: memberChange(member) }))
    .sort((a, b) => ORDER.indexOf(a.change) - ORDER.indexOf(b.change) || a.alpha.localeCompare(b.alpha));
}

/** "1 added, 4 reweighted"; "The same members and weights". */
export function memberDiffSummary(rows: readonly MemberDiffRow[]): string {
  const parts = ORDER.filter((change) => change !== "Unchanged").flatMap((change) => {
    const count = rows.filter((row) => row.change === change).length;
    return count > 0 ? [`${formatCount(count)} ${change.toLowerCase()}`] : [];
  });
  return parts.join(", ") || "The same members and weights";
}

const KEY_WORD: Record<string, string> = {
  "settings.weights.method": "Weight method",
  "settings.weights.cap": "Weight cap",
  "settings.weights.floor": "Weight floor",
  "settings.weights.max_change": "Change cap",
  "settings.correlation.threshold": "Correlation threshold",
  "settings.correlation.window_days": "Correlation window, days",
  "settings.correlation.min_days": "Correlation minimum, days",
  "settings.correlation.unstable_gap": "Unstable correlation gap",
  "settings.walk_forward.mode": "Walk-forward",
  "settings.walk_forward.window_days": "Training window, days",
  "settings.walk_forward.step_days": "Test step, days",
  "settings.walk_forward.embargo_days": "Embargo, days",
  "settings.holdout_months": "Holdout, months",
  "data.dataset": "Dataset",
  "data.as_of": "Data up to",
  "metrics.out_of_sample.sharpe_ratio": "Sharpe, out of sample",
  "metrics.out_of_sample.total_return": "Return, out of sample",
  "metrics.out_of_sample.max_drawdown": "MDD, out of sample",
};

const FRACTION = /\.(total_return|max_drawdown|annual_volatility|win_rate|fee_rate)$/;

function valueText(key: string, value: unknown): string {
  if (value === null || value === undefined) {
    return "-";
  }
  if (key === "settings.weights.method") {
    return methodName(value as WeightMethod);
  }
  if (key === "data.as_of") {
    return dayText(String(value));
  }
  if (typeof value === "number") {
    return FRACTION.test(key) ? formatPercent(value) : key.endsWith("_ratio") ? formatRatio(value) : String(value);
  }
  return String(value);
}

export interface ChangeRow {
  key: string;
  label: string;
  a: string;
  b: string;
}

export function changeRows(diff: StrategyDiff): ChangeRow[] {
  return diff.changes.map((change) => ({
    key: change.key,
    label: KEY_WORD[change.key] ?? change.key,
    a: valueText(change.key, change.a),
    b: valueText(change.key, change.b),
  }));
}

// -------------------------------------------------------------------------------------------------- stages

export const STAGE_WORD: Record<Stage["kind"], string> = { paper: "Paper stage", sandbox: "Sandbox stage", shadow: "Shadow stage" };

/** "running" until it ends. */
export const stageState = (stage: Stage) => (stage.last === null ? "Running" : `Ended ${dayText(stage.last)}`);

export function stageFacts(stage: Stage): string {
  return [
    `since ${dayText(stage.first)}`,
    plural(stage.days, "day"),
    plural(stage.decisions, "decision"),
    `${formatCount(stage.matched)} of ${formatCount(stage.checked)} checked matched`,
    stage.fills === null ? null : plural(stage.fills, "fill"),
    stage.errors === null ? null : plural(stage.errors, "error"),
  ]
    .filter(Boolean)
    .join(", ");
}

export function meetsText(meets: Stage["meets"]): string {
  if (meets.length === 0) {
    return "Meets no gate yet";
  }
  const targets = meets.map((target) => (target === "live" ? "a live" : "a sandbox"));
  return `Meets the gate for ${targets.join(" and ")} account`;
}

// ------------------------------------------------------------------------------------------------ accounts

/** The accounts a version can be put on: those of its venue's connector, live or sandbox.
 * GAP: Spec 40 does not say which accounts `assign` offers; the design offers those of the dataset's venue. */
export function venueAccounts(accounts: readonly StrategyAccount[], data: Pick<FitData, "venue">): StrategyAccount[] {
  const venue = data.venue?.source;
  return accounts.filter((account) => !venue || (account.key.split(":")[0] ?? "").replace(/-sandbox$/, "") === venue);
}

export function accountDetailText(account: StrategyAccount): string {
  const active = account.strategy?.active;
  const pending = account.strategy?.pending;
  const runs = active ? `Runs ${versionName(active.name, active.version)}` : "Runs no version";
  if (!pending) {
    return runs;
  }
  return `${runs}, ${pending.name && pending.version !== null ? versionName(pending.name, pending.version) : "unassign"} pending`;
}

// ----------------------------------------------------------------------------------------------- the forms

/** The refit's end date: a day inside the dataset, after the day it begins. */
export function endProblem(end: string, data: { start: string; end: string }): string | null {
  const time = Date.parse(`${end}T00:00:00Z`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(end) || Number.isNaN(time) || !new Date(time).toISOString().startsWith(end)) {
    return "Write the date as YYYY-MM-DD.";
  }
  if (end <= data.start) {
    return `The data begins on ${data.start}: pick a later day.`;
  }
  return end > data.end ? `The data ends on ${data.end}: pick that day or an earlier one.` : null;
}

/** The largest order of a paper session (`--max-order-value`): a number above 0. */
export function orderValueProblem(value: string): string | null {
  if (value.trim() === "") {
    return "A paper session of a version needs a largest order.";
  }
  return /^\d+(\.\d+)?$/.test(value.trim()) && Number(value) > 0 ? null : "Write a number above 0.";
}

// ------------------------------------------------------------------------------------------------- the job

/** A reproduce or a refit: one at a time. */
export interface DetailJob {
  kind: "reproduce" | "refit";
  /** NAME@V */
  ref: string;
  /** Sent, and not yet answered with a job. */
  job: StrategyJob | null;
  error: ErrorView | null;
}

export type JobAction =
  | { type: "send"; kind: DetailJob["kind"]; ref: string }
  | { type: "started"; job: StrategyJob }
  | { type: "refused"; error: ErrorView }
  | { type: "event"; event: StrategyJobEvent }
  | { type: "dismiss" };

export const isBusy = (state: DetailJob | null) => state !== null && state.error === null;

export function jobReducer(state: DetailJob | null, action: JobAction): DetailJob | null {
  switch (action.type) {
    case "send":
      return isBusy(state) ? state : { kind: action.kind, ref: action.ref, job: null, error: null };
    case "started":
      return state ? { ...state, job: action.job } : state;
    case "refused":
      return state ? { ...state, job: null, error: action.error } : state;
    case "event": {
      const { event } = action;
      if (!state?.job || event.job.id !== state.job.id) {
        return state;
      }
      if (event.type === "progress") {
        return { ...state, job: event.job };
      }
      return event.type === "failed" ? { ...state, job: null, error: event.error } : null;
    }
    case "dismiss":
      return null;
  }
}

// ----------------------------------------------------------------------------------------------- the dialogs

export type DetailDialog =
  /** `end` is the day the refit's data goes up to. */
  | { kind: "refit"; ref: string; end: string; tried: boolean }
  /** `value` is `--max-order-value` as typed. */
  | { kind: "paper"; ref: string; value: string; tried: boolean; sending: boolean; error: string | null };

export type DialogAction =
  | { type: "refit"; ref: string; end: string }
  | { type: "paper"; ref: string }
  | { type: "write"; text: string }
  /** The person pressed the main button: from now the field's problem shows. */
  | { type: "try" }
  | { type: "send" }
  | { type: "refused"; message: string }
  | { type: "close" };

export function dialogReducer(state: DetailDialog | null, action: DialogAction): DetailDialog | null {
  switch (action.type) {
    case "refit":
      return { kind: "refit", ref: action.ref, end: action.end, tried: false };
    case "paper":
      return { kind: "paper", ref: action.ref, value: "", tried: false, sending: false, error: null };
    case "write":
      if (state?.kind === "refit") {
        return { ...state, end: action.text };
      }
      return state ? { ...state, value: action.text, error: null } : state;
    case "try":
      return state ? { ...state, tried: true } : state;
    case "send":
      return state?.kind === "paper" ? { ...state, sending: true, error: null } : state;
    case "refused":
      return state?.kind === "paper" ? { ...state, sending: false, error: action.message } : state;
    case "close":
      return null;
  }
}
