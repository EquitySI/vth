/** The `vth` commands of the strategies area (Spec 40 section 11): one function per command the UI uses.
 *  Reads go through `run`, the long ones start jobs that the jobs panel shows (`startJob`).
 *  `strategies assign` and `unassign` are the switch dialog's: a preview changes nothing, a confirm sends the preview's own id. */
import { type CliEvent, opt, run } from "./cli";
import { type Job, startJob } from "./jobs";
import type {
  AssignChoice,
  AssignHistory,
  AssignPreview,
  MetricsBlock,
  Period,
  StrategiesView,
  StrategyDiff,
  StrategyFitRequest,
  StrategyShow,
  StrategyVersion,
  WeightMethod,
} from "../design/contract/strategies";

/** `strategies list` (`vt.strategies.list.v1`). */
export const strategiesList = () => run<StrategiesView>(["strategies", "list"]);

/** `strategies show NAME [--version V]` (`vt.strategies.show.v1`); the newest version when `version` is null. */
export const strategiesShow = (name: string, version: number | null) =>
  run<StrategyShow>(["strategies", "show", name, ...opt("version", version)]);

/** `strategies diff NAME@A NAME@B` (`vt.strategies.diff.v1`). */
export const strategiesDiff = (a: string, b: string) => run<StrategyDiff>(["strategies", "diff", a, b]);

/** `strategies save RUN --name NAME --note TEXT` (`vt.strategies.version.v1`). The note may be empty. */
export const strategiesSave = (runId: string, name: string, note: string) =>
  run<StrategyVersion>(["strategies", "save", runId, "--name", name, "--note", note]);

// -- the research side of the builder: the Returns view and the method check -------------------

/** One candidate of a Returns view: its own backtest of the target alone. */
export interface ReturnsCandidate {
  candidate: string;
  alpha: string;
  run: string;
  days: number;
  first_day: string;
  last_day: string;
  mean: number | null;
  vol: number | null;
  total_return: number | null;
}

/** `combined` of a Returns view: its candidates mixed with weights fitted walk-forward (Spec 40 section 18). */
export interface ReturnsCombined {
  method: WeightMethod;
  weights: { cap: number; floor: number; max_change: number };
  walk_forward: { mode: string; window_days: number; step_days: number; embargo_days: number };
  folds: {
    fold: number;
    train: Period;
    test: Period;
    method_used: WeightMethod;
    members: { candidate: string; target: number; weight: number }[];
    dropped: { candidate: string; reason: string; of: string | null }[];
  }[];
  next: { method_used: WeightMethod; members: { candidate: string; weight: number }[] };
  metrics: { out_of_sample: MetricsBlock; in_sample: MetricsBlock; equal_weight: MetricsBlock };
  /** The growth of 10,000 over the days of every test period. */
  series: { dates: string[]; equity: number[]; equal_weight: number[]; drawdown: number[] };
}

/** How the candidates are combined; a limit left out is the command's default. */
export interface ReturnsWeights {
  method: WeightMethod;
  cap?: number | undefined;
  floor?: number | undefined;
  max_change?: number | undefined;
}

/** `strategies returns` (`vt.strategies.returns.v1`): research only, never saved, never assignable. */
export interface ReturnsView {
  id: string;
  kind: "returns";
  research_only: true;
  assignable: false;
  profile: null;
  target: string;
  dataset: string;
  timezone: string;
  min_days: number;
  period: { start: string; end: string; days: number };
  candidates: ReturnsCandidate[];
  dates: string[];
  returns: Record<string, (number | null)[]>;
  correlation: { names: string[]; matrix: (number | null)[][] };
  /** Null without `--method`. */
  combined: ReturnsCombined | null;
  notes: string[];
}

/** `strategies returns --target SYMBOL --candidates a,b,c`, and `--method M` with its limits to combine them. A refusal is
 *  `STRATEGY_INVALID` whose problems carry the reason. */
export const strategiesReturns = (target: string, candidates: readonly string[], weights?: ReturnsWeights) =>
  run<ReturnsView>([
    ...["strategies", "returns", "--target", target.trim(), "--candidates", candidates.join(",")],
    ...(weights
      ? [...opt("method", weights.method), ...opt("cap", weights.cap), ...opt("floor", weights.floor), ...opt("max-change", weights.max_change)]
      : []),
  ]);

/** One finding of `strategies method-check`, at a line and a column of the source. */
export interface MethodProblem {
  severity: "error" | "warning";
  code: string;
  message: string;
  line: number;
  column: number;
  fix: string;
}

/** `strategies method-check -` (`vt.strategies.method_check.v1`). Check only: `ran` is always false, there are no weights. */
export interface MethodCheck {
  ok: boolean;
  ran: false;
  problems: MethodProblem[];
  params: { name: string; type: string; default: unknown; choices?: string[] | null }[];
  members: [];
  sum: null;
  rerun: null;
  hash: string | null;
}

/** Sends the source on stdin to `strategies method-check -`: it is read, never run, here or on the PC. */
export const strategiesMethodCheck = (source: string) => run<MethodCheck>(["strategies", "method-check", "-"], source);

// -- the switch of an account's version (Spec 40 section 10) -----------------------------------

/** What an account is to run: "NAME@V", "rollback" (the version before the current one) or "none" (unassign). */
export type SwitchTarget = string;

/** The argv of a preview: `strategies assign KEY NAME@V [--mode M [--symbol S]]`, `strategies assign KEY --rollback` or
 *  `strategies unassign KEY`. Nothing else starts with `strategies assign` or `strategies unassign`. Only a version takes a
 *  choice: a roll back gives the mode and the symbols of the row before. */
export const assignArgv = (account: string, target: SwitchTarget, choice?: AssignChoice): string[] =>
  target === "none"
    ? ["strategies", "unassign", account]
    : target === "rollback"
      ? ["strategies", "assign", account, "--rollback"]
      : ["strategies", "assign", account, target, ...(choice ? [...opt("mode", choice.mode), ...opt("symbol", choice.symbol)] : [])];

/** The confirm: the same argv with `--confirm PREVIEW_ID`. */
export const assignConfirmArgv = (account: string, target: SwitchTarget, previewId: string, choice?: AssignChoice): string[] => [
  ...assignArgv(account, target, choice),
  "--confirm",
  previewId,
];

/** `strategies assign|unassign KEY ...` without `--confirm` (`vt.strategies.assign.v1`): reads the account and changes nothing. */
export const strategiesAssign = (account: string, target: SwitchTarget, choice?: AssignChoice) =>
  run<AssignPreview>(assignArgv(account, target, choice));

/** The same with `--confirm PREVIEW_ID`: records the change when no gate failed and nothing moved since the preview. */
export const strategiesAssignConfirm = (account: string, target: SwitchTarget, previewId: string, choice?: AssignChoice) =>
  run<AssignPreview>(assignConfirmArgv(account, target, previewId, choice));

/** `strategies unassign KEY`: the preview of taking the account's version away; its positions stay as they are. */
export const strategiesUnassign = (account: string) => strategiesAssign(account, "none");

/** `strategies unassign KEY --confirm PREVIEW_ID`. */
export const strategiesUnassignConfirm = (account: string, previewId: string) => strategiesAssignConfirm(account, "none", previewId);

/** `strategies history KEY --limit N` (`vt.strategies.history.v1`), newest first. */
export const strategiesHistory = (account: string, limit: number) =>
  run<AssignHistory>(["strategies", "history", account, "--limit", limit]);

// -- jobs -------------------------------------------------------------------------------------

/** `strategies fit --request-json JSON`, with `--until correlation` for the correlation step. */
export const fitArgv = (request: StrategyFitRequest, until: "correlation" | null): string[] => [
  "strategies",
  "fit",
  "--request-json",
  JSON.stringify(request),
  ...(until ? ["--until", until] : []),
];

/** `strategies holdout RUN`: records the look. */
export const holdoutArgv = (runId: string): string[] => ["strategies", "holdout", runId];

/** `strategies reproduce NAME@V`. */
export const reproduceArgv = (ref: string): string[] => ["strategies", "reproduce", ref];

/** `strategies fit --from-version NAME@V --end DATE`. */
export const refitArgv = (ref: string, end: string): string[] => ["strategies", "fit", "--from-version", ref, "--end", end];

export type StrategyJobKind = "correlation" | "fit" | "holdout" | "reproduce" | "refit";

type Hooks = {
  onEvent?: (event: CliEvent) => void;
  onDone: (job: Job) => void;
};

/** Starts one of the strategy commands as a job and returns its id. */
export const startStrategyJob = (kind: StrategyJobKind, label: string, argv: string[], hooks: Hooks): string =>
  startJob(`strategy_${kind}`, label, argv, { meta: { strategy_job: kind }, onEvent: hooks.onEvent, onDone: hooks.onDone });
