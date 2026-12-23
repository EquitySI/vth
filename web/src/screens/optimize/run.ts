import type { OptimizeEvent, OptimizeProgress, OptimizeView } from "../../design/contract/optimize";
import type { ChartSeries } from "../../design/primitives";
import type { Trial } from "./types";

// The state of one optimization (S-11, /research/optimize/:id) that is not the server's: the view with its "Updated"
// mark and its trials (at most TRIAL_CAP, best first), and the stop question. Pure functions, so every transition has a
// test.

export interface RunModel {
  view: OptimizeView;
  /** The optimization finished while the screen was open: its result is marked Updated. */
  updated: boolean;
  /** The trials, best first; while it runs, the ones it has finished so far, unranked. */
  trials: Trial[];
  /** The run has more trials than were read. */
  more: number;
  /** The trials that came in while the screen was open, to mark New. */
  fresh: ReadonlySet<string>;
}

const NO_TRIALS: ReadonlySet<string> = new Set();

export function modelOf(view: OptimizeView, trials: Trial[] = [], updated = false, total = trials.length, fresh: ReadonlySet<string> = NO_TRIALS): RunModel {
  return { view, updated, trials, more: Math.max(0, total - trials.length), fresh };
}

function withProgress(model: RunModel, progress: OptimizeProgress): RunModel {
  return model.view.state === "running" ? { ...model, view: { ...model.view, progress } } : model;
}

/** A live message changes the view in place; a finished optimization is loaded again, so its result shows. */
export function applyEvent(model: RunModel, event: OptimizeEvent): RunModel {
  if (event.id !== model.view.id) {
    return model;
  }
  switch (event.type) {
    case "progress":
      return withProgress(model, event.progress);
    case "failed":
      return { ...model, view: { ...model.view, state: "failed", error: event.message } };
    case "cancelled":
      return { ...model, view: { ...model.view, state: "cancelled" } };
    case "finished":
      return model;
  }
}

/** The time a running optimization has run, from its start to `now`. */
export function elapsedMs(view: OptimizeView, now: Date): number {
  return Math.max(0, now.getTime() - new Date(view.started).getTime());
}

/** The share of the grid tried, 0 to 1, for the bar. */
export function shareDone(progress: OptimizeProgress | null): number {
  return progress === null || progress.total === 0 ? 0 : Math.min(1, progress.done / progress.total);
}

/** The ranking as two lines over rank: the objective on the train side and, with a split, on the test side. */
export function rankSeries(trials: readonly Trial[]): { train: ChartSeries; test: ChartSeries | null } | null {
  const ranked = trials.filter((trial) => trial.rank !== null && trial.objective.train !== null).sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0));
  if (ranked.length < 2) {
    return null;
  }
  const point = (trial: Trial, v: number | null) => ({ t: trial.rank ?? 0, v });
  const train: ChartSeries = { id: "train", label: "Train", color: "s1", dash: "solid", points: ranked.map((trial) => point(trial, trial.objective.train)) };
  const withTest = ranked.some((trial) => trial.objective.test !== null);
  const test: ChartSeries | null = withTest
    ? { id: "test", label: "Test", color: "s2", dash: "dash", points: ranked.map((trial) => point(trial, trial.objective.test)) }
    : null;
  return { train, test };
}

// ------------------------------------------------------------------------------------------------ local

export interface RunLocal {
  /** The question "Stop this optimization?" is open. */
  confirmCancel: boolean;
  cancelling: boolean;
  cancelFailed: string | null;
}

export const initialLocal: RunLocal = {
  confirmCancel: false,
  cancelling: false,
  cancelFailed: null,
};

export type RunAction =
  | { type: "askCancel" }
  | { type: "keepRunning" }
  | { type: "cancelling" }
  | { type: "cancelFailed"; message: string }
  | { type: "cancelled" };

export function runReducer(local: RunLocal, action: RunAction): RunLocal {
  switch (action.type) {
    case "askCancel":
      return { ...local, confirmCancel: true, cancelFailed: null };
    case "keepRunning":
      return { ...local, confirmCancel: false, cancelling: false };
    case "cancelling":
      return { ...local, cancelling: true, cancelFailed: null };
    case "cancelFailed":
      return { ...local, confirmCancel: false, cancelling: false, cancelFailed: action.message };
    case "cancelled":
      return { ...local, confirmCancel: false, cancelling: false };
  }
}
