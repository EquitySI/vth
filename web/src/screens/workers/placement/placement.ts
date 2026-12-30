import type { JobKind, JobNeeds, PlaceWorker, PlacementOptions, Target, WorkerFit, WorkerState } from "../../../design/contract/workers";
import { MAIN_TARGET } from "../../../design/contract/workers";

// Where a job runs (UX-10 W2), pure: the placement rules of the plan as one function, and the words each answer says.
// A named worker always wins and is never swapped; otherwise the only ready worker; otherwise the main if the job's kind
// runs there; with several ready, ask once and keep the answer for the job. A worker that did not answer is "unchecked:
// not asked", never "missing". The reason is always a line of words on screen, never a hidden choice.

/** What the person picked in "Run on": Auto, this main, or a worker's id. */
export type Asked = "auto" | Target;

export interface Named {
  target: Target;
  name: string;
}

export type Lack =
  | { what: "dataset"; id: string; hash: string; size_bytes: number }
  | { what: "plugin"; id: string; version: string; has: string | null; install: string };

export type Verdict =
  /** Not one worker is paired: the main runs it. */
  | { kind: "no_workers" }
  /** The person picked this main. */
  | { kind: "main_named" }
  /** The person picked a ready worker. */
  | ({ kind: "named" } & Named)
  /** The person picked a worker that did not answer: the job waits, queued, until it does. */
  | ({ kind: "named_unchecked" } & Named)
  /** The person picked a worker that cannot take jobs now (offline, incompatible): it is never swapped. */
  | ({ kind: "named_down"; state: WorkerState } & Named)
  /** The person picked a worker that lacks a dataset or a plugin the job needs. */
  | ({ kind: "refused"; lack: Lack } & Named)
  /** Auto, and exactly one worker is ready. */
  | ({ kind: "only_ready" } & Named)
  /** Auto, no worker is ready, and this kind runs on the main. */
  | { kind: "main_fallback" }
  /** Auto, no worker is ready, and this kind never runs on the main. */
  | { kind: "none_ready" }
  /** Auto, several are ready, nothing chosen yet: ask once. */
  | { kind: "ask"; ready: Named[] }
  /** Auto, several were ready and the person chose one: kept for this job. */
  | ({ kind: "chosen"; of: number } & Named)
  /** The job needs a broker login: it stays on the main, with no control. */
  | { kind: "main_only" };

export interface Decision {
  verdict: Verdict;
  /** Where the job goes now; null while the person must answer or the pick is refused. */
  target: Target | null;
  /** Workers that did not answer in Auto: said in words, never counted as missing. */
  unchecked: string[];
  /** Workers that answered and lack something, in Auto: said with what they lack. */
  lacking: { name: string; lack: Lack }[];
  /** Workers the job may go to that lack its dataset: the main sends it when the job starts. */
  sending: { name: string; dataset: string }[];
}

/** The kinds the main runs itself when no worker is ready. Every compute kind may; the rule stays a set so a kind
 * that must not run on the main (none today) is one line. */
export const RUNS_ON_MAIN: ReadonlySet<JobKind> = new Set<JobKind>(["backtest", "optimize", "data_download", "alpha_check"]);

/** Whether a viewer may use the control: the main's console and a laptop (operator) may start compute; a phone may not. */
export function canPlace(viewer: "main" | "operator" | "mobile"): boolean {
  return viewer !== "mobile";
}

/** What keeps the job off a worker. A dataset the main sends when the job starts does not. */
function lackOf(fit: WorkerFit | undefined): Lack | null {
  if (!fit) {
    return null;
  }
  if (fit.missing_dataset && !fit.missing_dataset.sent) {
    const { id, hash, size_bytes } = fit.missing_dataset;
    return { what: "dataset", id, hash, size_bytes };
  }
  if (fit.missing_plugin) {
    return { what: "plugin", ...fit.missing_plugin };
  }
  return null;
}

/** A worker that takes jobs (paired, not revoked). */
const paired = (worker: PlaceWorker) => worker.state !== "revoked";
/** A worker that answers now and whose readiness was read. */
const answered = (worker: PlaceWorker, fit: WorkerFit | undefined) => worker.state === "connected" && fit?.checked === true;
/** A worker that may answer soon: not proof of anything missing. */
const waiting = (worker: PlaceWorker, fit: WorkerFit | undefined) =>
  worker.state === "reconnecting" || worker.state === "checking" || (worker.state === "connected" && fit?.checked !== true);
/** A worker nothing is known of now: not asked, which is never "missing". */
const unasked = (worker: PlaceWorker, fit: WorkerFit | undefined) => waiting(worker, fit) || (worker.state === "offline" && fit?.checked !== true);

/** The rules of the plan, in their order. `choice` is the worker the person chose when several were ready. */
export function decide(options: Pick<PlacementOptions, "workers" | "fits">, needs: JobNeeds, asked: Asked, choice: Target | null = null): Decision {
  const none = { unchecked: [], lacking: [], sending: [] };
  if (needs.needs_login) {
    return { verdict: { kind: "main_only" }, target: MAIN_TARGET, ...none };
  }
  const workers = options.workers.filter(paired);
  const fitOf = (id: string) => options.fits.find((fit) => fit.worker_id === id);
  const sendingTo = (places: readonly Named[]) =>
    places.flatMap(({ target, name }) => {
      const dataset = fitOf(target)?.missing_dataset;
      return dataset?.sent ? [{ name, dataset: dataset.id }] : [];
    });
  if (asked === MAIN_TARGET) {
    return { verdict: { kind: "main_named" }, target: MAIN_TARGET, ...none };
  }
  if (asked !== "auto") {
    const worker = workers.find((one) => one.id === asked);
    if (!worker) {
      // The worker was revoked or removed since it was picked: Auto decides, and says so through its own line.
      return decide(options, needs, "auto", choice);
    }
    const named = { target: worker.id, name: worker.name };
    const fit = fitOf(worker.id);
    if (worker.state === "offline" || worker.state === "incompatible") {
      return { verdict: { kind: "named_down", state: worker.state, ...named }, target: null, ...none };
    }
    if (waiting(worker, fit)) {
      return { verdict: { kind: "named_unchecked", ...named }, target: worker.id, ...none };
    }
    const lack = lackOf(fit);
    if (lack) {
      return { verdict: { kind: "refused", lack, ...named }, target: null, ...none };
    }
    return { verdict: { kind: "named", ...named }, target: worker.id, ...none, sending: sendingTo([named]) };
  }
  if (workers.length === 0) {
    return { verdict: { kind: "no_workers" }, target: MAIN_TARGET, ...none };
  }
  const unchecked = workers.filter((one) => unasked(one, fitOf(one.id))).map((one) => one.name);
  const lacking = workers.flatMap((one) => {
    const lack = answered(one, fitOf(one.id)) ? lackOf(fitOf(one.id)) : null;
    return lack ? [{ name: one.name, lack }] : [];
  });
  const ready = workers.filter((one) => answered(one, fitOf(one.id)) && lackOf(fitOf(one.id)) === null).map((one) => ({ target: one.id, name: one.name }));
  const extra = { unchecked, lacking, sending: [] };
  if (ready.length === 1 && ready[0]) {
    return { verdict: { kind: "only_ready", ...ready[0] }, target: ready[0].target, ...extra, sending: sendingTo(ready) };
  }
  if (ready.length === 0) {
    return RUNS_ON_MAIN.has(needs.kind)
      ? { verdict: { kind: "main_fallback" }, target: MAIN_TARGET, ...extra }
      : { verdict: { kind: "none_ready" }, target: null, ...extra };
  }
  const chosen = ready.find((one) => one.target === choice);
  if (chosen) {
    return { verdict: { kind: "chosen", of: ready.length, ...chosen }, target: chosen.target, ...extra, sending: sendingTo([chosen]) };
  }
  return { verdict: { kind: "ask", ready }, target: null, ...extra, sending: sendingTo(ready) };
}

/** The short form of a content hash: its first 8 characters. */
export const short = (hash: string) => hash.slice(0, 8);

/** What a worker lacks, in one sentence. */
export function lackText(name: string, lack: Lack): string {
  if (lack.what === "dataset") {
    return `${name} has no dataset ${lack.id} (hash ${short(lack.hash)}).`;
  }
  return lack.has === null ? `${name} lacks plugin ${lack.id} ${lack.version}.` : `${name} has plugin ${lack.id} ${lack.has}; this job needs ${lack.version}.`;
}

/** What a refused worker lacks, short, for the reason line: the notice under it says the rest. */
function lackShort(lack: Lack): string {
  if (lack.what === "dataset") {
    return `it lacks dataset ${lack.id}.`;
  }
  return lack.has === null ? `it lacks plugin ${lack.id} ${lack.version}.` : `its plugin ${lack.id} is ${lack.has}, this job needs ${lack.version}.`;
}

/** The reason line under "Run on": always there, in words. */
export function reasonText(decision: Decision, mainName: string): string {
  const { verdict } = decision;
  switch (verdict.kind) {
    case "no_workers":
      return "No workers: this runs on the main.";
    case "main_named":
      return `Named by you: ${mainName}, the main.`;
    case "named":
      return `Named by you: ${verdict.name}.`;
    case "named_unchecked":
      return `Named by you: ${verdict.name}. Unchecked: it does not answer now. A named worker is never swapped: the main refuses the job if it still does not answer.`;
    case "named_down":
      return `Named by you: ${verdict.name}, which is ${verdict.state}. A named worker is never swapped: choose another, or Auto.`;
    case "refused":
      return `Named by you: ${verdict.name}. Refused: ${lackShort(verdict.lack)}`;
    case "only_ready":
      return `Auto: only ready worker, ${verdict.name}.`;
    case "main_fallback":
      return "Main: no worker ready.";
    case "none_ready":
      return "No worker ready, and this kind of job does not run on the main. Wait for a worker, or add one.";
    case "ask":
      return `${verdict.ready.length} workers ready: choose one. Your choice is kept for this job.`;
    case "chosen":
      return `${verdict.of} workers ready: ${verdict.name}, chosen by you. Kept for this job.`;
    case "main_only":
      return "Stays on this main: this download needs your broker login. No credential leaves the main.";
  }
}

/** The second line under the reason: the dataset the main sends first and, in Auto, who was not asked and who lacks
 * what. Null when there is nothing to add. */
export function asideText(decision: Decision): string | null {
  const parts = [
    ...decision.unchecked.map((name) => `${name}: unchecked, not asked`),
    ...decision.lacking.map(({ name, lack }) => `${name}: lacks ${lack.what} ${lack.id}`),
  ];
  const sending = decision.sending.map(({ name, dataset }) => `${name} has no dataset ${dataset}: the main sends it when the job starts.`);
  const lines = parts.length === 0 ? sending : [...sending, `${parts.join("; ")}.`];
  return lines.length === 0 ? null : lines.join(" ");
}

/** The `--on` words of the form's command. None while no worker is paired, the job stays on the main, or the workers
 * could not be read: it runs here, as before workers. Auto lets the main decide by the same rules and keep the reason
 * on the job; with several ready, the worker the person chose is named. */
export function onWords(decision: Decision | null, asked: Asked, choice: Target | null): string[] {
  if (!decision || decision.verdict.kind === "no_workers" || decision.verdict.kind === "main_only") {
    return [];
  }
  if (asked === MAIN_TARGET) {
    return ["--on", "main"];
  }
  if (asked !== "auto") {
    return ["--on", asked];
  }
  return decision.verdict.kind === "chosen" && choice !== null ? ["--on", choice] : ["--on", "auto"];
}

/** The options of "Run on": Auto, this main, then each paired worker with its state; the ones that cannot take a job are
 * off and say why. */
export interface PlaceOption {
  value: Asked;
  label: string;
  detail: string;
  disabled: boolean;
  state: WorkerState | null;
}

export function placeOptions(options: PlacementOptions): PlaceOption[] {
  const workers = options.workers.filter(paired);
  const fitOf = (id: string) => options.fits.find((fit) => fit.worker_id === id);
  return [
    { value: "auto", label: "Auto", detail: "The main decides by the rules and says why", disabled: false, state: null },
    { value: MAIN_TARGET, label: `This main (${options.main_name})`, detail: "Runs here, on the main", disabled: false, state: null },
    ...workers.map((worker): PlaceOption => {
      const fit = fitOf(worker.id);
      const lack = worker.state === "connected" ? lackOf(fit) : null;
      const detail =
        worker.state === "offline" && fit?.checked === true
          ? `Offline: ${worker.reason}`
          : worker.state === "incompatible"
            ? `Incompatible: ${worker.reason}`
            : unasked(worker, fit)
              ? "Unchecked: not asked"
              : lack
                ? `Lacks ${lack.what} ${lack.id}`
                : worker.load
                  ? worker.load.capacity === null
                    ? `Ready, ${worker.load.running} running`
                    : `Ready, ${worker.load.running} of ${worker.load.capacity} jobs`
                  : "Ready";
      return { value: worker.id, label: worker.name, detail, disabled: worker.state === "offline" || worker.state === "incompatible", state: worker.state };
    }),
  ];
}
