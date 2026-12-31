import type { PlacementOptions, Target } from "../../../design/contract/workers";
import { MAIN_TARGET } from "../../../design/contract/workers";
import type { PlacementTone } from "../parts";
import { asideText, decide, lackText, placeOptions, reasonText, type Asked, type Decision, type Lack } from "./placement";

// The state of "Run on" on a form, pure: what the main answered, what the person picked, the dataset on its way to a
// worker, and the job once placed. `viewOf` turns it into what the form draws and whether Start may be pressed.

/** Where the command put the job, from the `dispatch` block of its answer or its "placement:" notice. */
export interface Dispatched {
  job_id: string;
  /** "main", or the worker's name and id. */
  where: string;
  /** The reason the main kept on the job: "only ready worker: X". */
  reason: string;
  /** The command answered: the job is over. A "placement:" notice comes while it runs. */
  ended: boolean;
}

export interface PlacementModel {
  /** Null while the main is read. */
  options: PlacementOptions | null;
  failed: string | null;
  asked: Asked;
  /** The worker chosen when several were ready: kept for this job. */
  choice: Target | null;
  copied: string | null;
  placed: Dispatched | null;
}

export function initialPlacement(asked: Asked = "auto"): PlacementModel {
  return { options: null, failed: null, asked, choice: null, copied: null, placed: null };
}

export type PlacementAction =
  | { type: "loaded"; options: PlacementOptions }
  | { type: "failed"; message: string }
  | { type: "pick"; asked: Asked }
  | { type: "choose"; target: Target }
  | { type: "copied"; text: string }
  | { type: "placed"; dispatched: Dispatched }
  | { type: "clear" };

export function placementReducer(model: PlacementModel, action: PlacementAction): PlacementModel {
  switch (action.type) {
    case "loaded":
      return { ...model, options: action.options, failed: null };
    case "failed":
      // What was read before is of another job: with no answer for this one it runs on the main.
      return { ...model, options: null, failed: action.message };
    case "pick":
      return { ...model, asked: action.asked };
    case "choose":
      return { ...model, choice: action.target };
    case "copied":
      return { ...model, copied: action.text };
    case "placed":
      return { ...model, placed: action.dispatched };
    case "clear":
      return { ...model, placed: null };
  }
}

/** The place a reason names: "only ready worker: gpu-box" and "named by you: gpu-box" name the worker; every other reason is the main's. */
function placeOfReason(reason: string): string {
  return /^(?:named by you|only ready worker): (.+)$/.exec(reason)?.[1] ?? "the main";
}

/** "gpu-box (n_1a2b)" as the command names a worker: the name alone, the id is on its job's page. */
const nameOfWhere = (where: string): string => where.replace(/ \(n_[^)]*\)$/, "");

/** The `dispatch` block of a command's answer, or the "placement: REASON (job ID)" notice it streams first. */
export function dispatchedOf(value: unknown): Dispatched | null {
  if (typeof value === "string") {
    const found = /^placement: (.+) \(job ([^)\s]+)\)$/.exec(value);
    return found?.[1] && found[2] ? { job_id: found[2], where: placeOfReason(found[1]), reason: found[1], ended: false } : null;
  }
  if (value && typeof value === "object") {
    const block = value as Record<string, unknown>;
    if (typeof block.job_id === "string" && typeof block.placement === "string") {
      return { job_id: block.job_id, where: typeof block.where === "string" ? nameOfWhere(block.where) : "", reason: block.placement, ended: true };
    }
  }
  return null;
}

export interface Refusal {
  worker: string;
  lack: Lack;
  /** The sentence of the refusal. */
  text: string;
}

export interface PlacementView {
  decision: Decision | null;
  /** The reason line and its tone; "Reading the workers" while the main is read. */
  reason: { text: string; tone: PlacementTone; aside: string | null };
  /** Ask once: the ready workers as buttons. */
  ask: { value: string; label: string }[];
  refusal: Refusal | null;
  /** Why Start is off because of placement; null when it may be pressed. */
  blocked: string | null;
  /** The control is shown: not for a download that needs a broker login. */
  control: boolean;
  /** Where the job goes now, by name. */
  where: string | null;
}

function toneOf(decision: Decision): PlacementTone {
  switch (decision.verdict.kind) {
    case "refused":
    case "named_down":
    case "none_ready":
      return "danger";
    case "ask":
    case "named_unchecked":
      return "warning";
    case "main_only":
      return "muted";
    default:
      return "info";
  }
}

export function nameOfTarget(options: PlacementOptions, target: Target | null): string | null {
  if (target === null) {
    return null;
  }
  return target === MAIN_TARGET ? options.main_name : (options.workers.find((one) => one.id === target)?.name ?? target);
}

/** The main's own message may end without a stop; another sentence follows it here. */
const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

export function viewOf(model: PlacementModel): PlacementView {
  const { options } = model;
  if (!options) {
    return {
      decision: null,
      reason: model.failed
        ? { text: `The workers could not be read: ${sentence(model.failed)} It runs on this main.`, tone: "warning", aside: null }
        : { text: "Reading the workers…", tone: "muted", aside: null },
      ask: [],
      refusal: null,
      blocked: null,
      control: true,
      where: null,
    };
  }
  if (options.refused) {
    return {
      decision: null,
      reason: { text: `From a remote it runs on ${options.main_name}, the main: the workers are chosen at the main's own console.`, tone: "muted", aside: null },
      ask: [],
      refusal: null,
      blocked: null,
      control: false,
      where: options.main_name,
    };
  }
  const decision = decide(options, options.needs, model.asked, model.choice);
  const { verdict } = decision;
  const refusal = verdict.kind === "refused" ? { worker: verdict.name, lack: verdict.lack, text: lackText(verdict.name, verdict.lack) } : null;
  const blocked =
    verdict.kind === "ask"
      ? "Choose a worker under Run on first."
      : verdict.kind === "refused"
        ? `${verdict.name} lacks what this job needs: install it there, or choose another worker.`
        : verdict.kind === "named_down"
          ? `${verdict.name} cannot take a job now: choose another worker, or Auto.`
          : verdict.kind === "none_ready"
            ? "No worker is ready for this job."
            : null;
  return {
    decision,
    reason: { text: reasonText(decision, options.main_name), tone: toneOf(decision), aside: verdict.kind === "main_only" ? null : asideText(decision) },
    ask: verdict.kind === "ask" ? verdict.ready.map((one) => ({ value: one.target, label: one.name })) : [],
    refusal,
    blocked,
    control: verdict.kind !== "main_only",
    where: nameOfTarget(options, decision.target),
  };
}

/** The rows of "Run on". */
export { placeOptions };
