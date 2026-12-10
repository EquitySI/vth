/** The `vth` commands of the strategies area (Spec 40 section 11): one function per command the UI uses.
 *  Reads go through `run`, the long ones start jobs that the jobs panel shows (`startJob`).
 *  There is no `strategies assign` here: switching an account's version is NEXT-50's. */
import { type CliEvent, opt, run } from "./cli";
import { type Job, startJob } from "./jobs";
import type {
  StrategiesView,
  StrategyDiff,
  StrategyFitRequest,
  StrategyShow,
  StrategyVersion,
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
