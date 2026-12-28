import type { ScheduleNodes } from "../../api/nodes";
import type { BotCommand, RunInfo, ScheduleItem } from "../../design/contract/schedules";
import type { Worker, WorkerState } from "../../design/contract/workers";
import { RUN_LABEL, problemText } from "./format";

// Where a command schedule runs (Spec 32 section 7.2), pure: `main`, or the worker it names. There is no Auto. An agent
// task always runs on the main. A worker takes a command only when its owner let it (`--accept-commands`), it is
// connected and holds no credential, and the command uses no secret and no working folder. A worker that is not ready at
// the time of a run gives a skipped run: the run never goes to another machine.

export type { ScheduleNodes };

/** What `on` names for the main. */
export const ON_MAIN = "main";

/** The command a worker's own console types to take commands. */
export const ACCEPT_COMMANDS = "vth serve --node --accept-commands";

/** The most files besides its program a command may pin to run on a worker. */
export const WORKER_FILES = 16;

export interface RunsOnOption {
  /** `main` or the worker's node id. */
  on: string;
  name: string;
  state: WorkerState | "main";
  /** It takes this command now. */
  ok: boolean;
  /** It may be picked: a worker that is away now may be (its runs are skipped until it is back), one that refuses may not. */
  selectable: boolean;
  reason: string | null;
  /** The command to type at the worker's own console to fix it. */
  console: string | null;
}

/** Why the command stays on the main, or null when a worker may run it. */
export function lockedToMain(command: BotCommand | null): string | null {
  if (command === null) {
    return null;
  }
  const secrets = [...command.secret_env, ...command.secret_out].map((secret) => secret.name);
  if (secrets.length > 0) {
    return `Stays on this main: this command uses secrets (${secrets.join(", ")}). No credential leaves the main.`;
  }
  if (command.cwd !== null) {
    return "Stays on this main: this command uses a working folder.";
  }
  const files = command.files.length - 1;
  return files > WORKER_FILES ? `Stays on this main: it pins ${files} files; the limit is ${WORKER_FILES}.` : null;
}

/** Why a worker does not take a command now; null when it does, or when it was not asked. `passes` when it may be ready
 * again with nobody doing anything here. */
function workerProblem(worker: Worker): { reason: string; short: string; console: string | null; passes: boolean } | null {
  switch (worker.state) {
    case "revoked":
      return { reason: `${worker.name} is revoked`, short: "revoked", console: null, passes: false };
    case "incompatible":
      return { reason: `${worker.name} is incompatible: ${worker.reason}`, short: "incompatible", console: null, passes: false };
    case "offline":
    case "reconnecting":
    case "checking":
      return { reason: `${worker.name} is ${worker.state}: ${worker.reason}`, short: worker.state, console: null, passes: true };
    case "connected":
      break;
  }
  if (worker.not_ready && worker.not_ready.length > 0) {
    return { reason: `${worker.name} is not ready: ${worker.not_ready.join("; ")}`, short: worker.not_ready.join("; "), console: null, passes: false };
  }
  return worker.accepts_commands === false
    ? { reason: `${worker.name} does not accept commands.`, short: "does not accept commands", console: ACCEPT_COMMANDS, passes: false }
    : null;
}

/** The choices of Runs on: the main first and always allowed, then each worker with whether it may run the command and
 * why not. A revoked worker is not offered, unless the schedule still names it. */
export function runsOnOptions(command: BotCommand | null, nodes: Pick<ScheduleNodes, "main" | "workers">, on: string): RunsOnOption[] {
  const locked = lockedToMain(command);
  const main: RunsOnOption = { on: ON_MAIN, name: nodes.main.name, state: "main", ok: true, selectable: true, reason: null, console: null };
  const workers = nodes.workers
    .filter((worker) => worker.state !== "revoked" || worker.id === on)
    .map((worker): RunsOnOption => {
      const base = { on: worker.id, name: worker.name, state: worker.state };
      if (locked !== null) {
        return { ...base, ok: false, selectable: false, reason: locked, console: null };
      }
      const problem = workerProblem(worker);
      return problem ? { ...base, ok: false, selectable: problem.passes, reason: problem.reason, console: problem.console } : { ...base, ok: true, selectable: true, reason: null, console: null };
    });
  return [main, ...workers];
}

/** The line under Runs on: where the runs go, and what happens when that node is not ready. */
export function runsOnLine(option: Pick<RunsOnOption, "on" | "name">): string {
  return option.on === ON_MAIN
    ? `${option.name === "" ? "Runs on this main." : `Runs on ${option.name}, this main.`} The scheduler and every agent task run here too.`
    : `Runs on ${option.name}: the worker you named. If it is not ready at run time the run is skipped; it is never moved to another machine.`;
}

/** The warning of a schedule saved on a worker that is away now. */
export function notConnectedWarning(name: string, state: WorkerState): string {
  return `${name} is ${state}. Runs will be skipped: worker not ready (${state}).`;
}

// -- the node of a schedule and of a run ----------------------------------------------------------------------------

/** A node as a schedule or a run draws it. `state` is left out when it is not known: this device may not list the
 * workers, or the worker is not paired any more. */
export interface NodeView {
  /** The key of its page. */
  id: string;
  name: string;
  main: boolean;
  state?: WorkerState | undefined;
}

export function nodeOf(on: string, nodes: ScheduleNodes | null): NodeView {
  if (on === ON_MAIN) {
    return { id: nodes?.main.id ?? ON_MAIN, name: nodes?.main.name ?? "", main: true };
  }
  const worker = nodes?.workers.find((one) => one.id === on);
  return { id: on, name: worker?.name ?? on, main: false, ...(worker ? { state: worker.state } : {}) };
}

/** Where a run ran: the worker it was sent to, else the main; null for a skipped run, which ran nowhere. */
export function runNode(run: Pick<RunInfo, "node_id" | "status">, nodes: ScheduleNodes | null): NodeView | null {
  return run.status === "skipped" ? null : nodeOf(run.node_id ?? ON_MAIN, nodes);
}

/** A run skipped because its worker was not ready. */
export function isPlacementSkip(run: Pick<RunInfo, "status" | "reason">): boolean {
  return run.status === "skipped" && run.reason === "placement";
}

/** A run lost with its worker. */
export function isLost(run: Pick<RunInfo, "status" | "error">): boolean {
  return run.status === "failed" && run.error?.code === "LOST";
}

/** The state of a run in words: the two states of a worker say what happened to it. */
export function runStateText(run: Pick<RunInfo, "status" | "reason" | "error">): string {
  if (isPlacementSkip(run)) {
    return "Skipped: worker not ready";
  }
  return isLost(run) ? "Failed: worker lost" : RUN_LABEL[run.status];
}

/** Why a lost run is not retried. */
export const NOT_RETRIED = "Not retried: a command may have side effects. It runs again at its next time or with Run now.";

/** What went wrong with a run, or why it did not run: a lost one says why it is not retried. */
export function runProblem(run: Pick<RunInfo, "status" | "reason" | "error">): string | null {
  return isLost(run) ? NOT_RETRIED : problemText(run);
}

/** The notice at the top of a schedule whose worker does not take its runs now; null when it does, when it runs on the
 * main, and when this device cannot know. */
export function nodeNotice(item: Pick<ScheduleItem, "on">, nodes: ScheduleNodes | null): { title: string; name: string; console: string | null } | null {
  if (item.on === ON_MAIN || nodes === null || !nodes.listed) {
    return null;
  }
  const worker = nodes.workers.find((one) => one.id === item.on);
  if (!worker) {
    return { title: `${item.on} is not a paired worker. Runs are skipped: worker not ready.`, name: item.on, console: null };
  }
  const problem = workerProblem(worker);
  if (!problem) {
    return null;
  }
  const lead = problem.console ? problem.reason : worker.state === "connected" ? `${worker.name} is not ready.` : `${worker.name} is ${worker.state}.`;
  return { title: `${lead} Runs are skipped: worker not ready (${problem.short}).`, name: worker.name, console: problem.console };
}
