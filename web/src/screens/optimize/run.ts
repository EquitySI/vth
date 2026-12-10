import type { OptimizeEvent, OptimizeProgress, OptimizeView } from "../../design/contract/optimize";
import type { ChartSeries } from "../../design/primitives";
import type { Step, StepsPage } from "../../design/contract/runs";

// The state of one optimization (S-11, /optimize/:id) that is not the server's: the view with its
// "Updated" mark and the ranking loaded so far, the cancel question, and which page of the ranking is
// loading. Pure functions, so every transition has a test.

export interface RunModel {
  view: OptimizeView;
  /** The optimization finished while the screen was open: its result is marked Updated. */
  updated: boolean;
  /** The ranking loaded so far: page 1 from the view, then each page asked for with Show 25 more. */
  steps: Step[];
  /** The last page of the ranking that is loaded; 0 while there is none. */
  page: number;
}

export function modelOf(view: OptimizeView, updated = false): RunModel {
  return { view, updated, steps: view.steps?.steps ?? [], page: view.steps?.page ?? 0 };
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

/** One more page of the ranking, appended once and only when it is the next one. */
export function withSteps(model: RunModel, page: StepsPage): RunModel {
  if (page.page !== model.page + 1) {
    return model;
  }
  return { ...model, steps: [...model.steps, ...page.steps], page: page.page };
}

export function totalSteps(model: RunModel): number {
  return model.view.steps?.total ?? model.steps.length;
}

export function hasMoreSteps(model: RunModel): boolean {
  return model.steps.length < totalSteps(model);
}

/** How many steps Show more adds when `loaded` are shown: a page, or what is left of the ranking. */
export function moreSteps(view: OptimizeView, loaded: number): number {
  const total = view.steps?.total ?? loaded;
  return Math.max(0, Math.min(view.steps?.page_size ?? 25, total - loaded));
}

export function nextBatch(model: RunModel): number {
  return moreSteps(model.view, model.steps.length);
}

export function nextStepsPage(model: RunModel): number {
  return model.page + 1;
}

/** The time a running optimization has run, from its start to `now`. */
export function elapsedMs(view: OptimizeView, now: Date): number {
  return Math.max(0, now.getTime() - new Date(view.started).getTime());
}

/** The share of the grid tried, 0 to 1, for the bar. */
export function shareDone(progress: OptimizeProgress | null): number {
  return progress === null || progress.total === 0 ? 0 : Math.min(1, progress.done / progress.total);
}

/** The ranking as two lines over rank: the objective in-sample and, with a split, out-of-sample. */
export function rankSeries(steps: readonly Step[]): { train: ChartSeries; test: ChartSeries | null } | null {
  const ranked = steps.filter((step) => step.rank !== null && step.train !== null);
  if (ranked.length < 2) {
    return null;
  }
  const point = (step: Step, v: number | null) => ({ t: step.rank ?? 0, v });
  const train: ChartSeries = {
    id: "train",
    label: "In-sample",
    color: "s1",
    dash: "solid",
    points: ranked.map((step) => point(step, step.train)),
  };
  const withTest = ranked.some((step) => step.test !== null);
  const test: ChartSeries | null = withTest
    ? { id: "test", label: "Out-of-sample", color: "s2", dash: "dash", points: ranked.map((step) => point(step, step.test)) }
    : null;
  return { train, test };
}

// ------------------------------------------------------------------------------------------------ local

export interface RunLocal {
  /** The question "Cancel this optimization?" is open. */
  confirmCancel: boolean;
  cancelling: boolean;
  cancelFailed: string | null;
  stepsBusy: boolean;
  stepsFailed: boolean;
}

export const initialLocal: RunLocal = {
  confirmCancel: false,
  cancelling: false,
  cancelFailed: null,
  stepsBusy: false,
  stepsFailed: false,
};

export type RunAction =
  | { type: "askCancel" }
  | { type: "keepRunning" }
  | { type: "cancelling" }
  | { type: "cancelFailed"; message: string }
  | { type: "cancelled" }
  | { type: "stepsStarted" }
  | { type: "stepsDone" }
  | { type: "stepsFailed" };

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
    case "stepsStarted":
      return { ...local, stepsBusy: true, stepsFailed: false };
    case "stepsDone":
      return { ...local, stepsBusy: false };
    case "stepsFailed":
      return { ...local, stepsBusy: false, stepsFailed: true };
  }
}
