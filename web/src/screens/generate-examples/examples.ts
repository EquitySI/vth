import type { ErrorView } from "../../design/contract/common";
import { EXAMPLE_STEPS, type ExamplesResult, type ExamplesStep, type ExamplesView } from "../../design/contract/overview";

// The phases of Generate examples (Spec 16 section 18.32) as one reducer: offer, confirm, running, then
// done or partial, or error when the command cannot start. The view only draws `ExamplesView`.

export type ExamplesAction =
  | { type: "loaded"; view: ExamplesView }
  | { type: "ask" }
  | { type: "cancel" }
  | { type: "start" }
  | { type: "step"; step: ExamplesStep }
  | { type: "finish"; result: ExamplesResult }
  | { type: "fail"; error: ErrorView }
  | { type: "dismiss" };

export function initialExamples(): ExamplesView {
  return {
    phase: "offer",
    status: { generated: false, at: null, done: 0, failed: 0, running: false, guide: null },
    steps: [],
    created: null,
    error: null,
    job: null,
  };
}

function counted(steps: readonly ExamplesStep[]) {
  return {
    done: steps.filter((step) => step.state === "ok").length,
    failed: steps.filter((step) => step.state === "failed").length,
  };
}

export function examplesReducer(model: ExamplesView, action: ExamplesAction): ExamplesView {
  switch (action.type) {
    case "loaded":
      return action.view;
    case "ask":
      // Only an idle screen asks; a run that is going is never started a second time.
      return model.phase === "running" ? model : { ...model, phase: "confirm", error: null };
    case "cancel":
      return model.phase === "confirm" ? { ...model, phase: "offer" } : model;
    case "start":
      if (model.phase !== "confirm" && model.phase !== "partial" && model.phase !== "error") {
        return model;
      }
      return {
        phase: "running",
        status: { generated: false, at: null, done: 0, failed: 0, running: true, guide: model.status?.guide ?? null },
        steps: [],
        created: null,
        error: null,
        job: null,
      };
    case "step": {
      if (model.phase !== "running") {
        return model;
      }
      const others = model.steps.filter((step) => step.index !== action.step.index);
      const steps = [...others, action.step].sort((a, b) => a.index - b.index);
      return { ...model, steps, status: model.status ? { ...model.status, ...counted(steps), running: true } : model.status };
    }
    case "finish": {
      const { result } = action;
      const steps = result.steps.map<ExamplesStep>((step) => ({ ...step, total: EXAMPLE_STEPS.length }));
      return {
        phase: result.failed > 0 ? "partial" : "done",
        status: { generated: true, at: result.finished, done: result.done, failed: result.failed, running: false, guide: result.guide },
        steps,
        created: result.created,
        error: null,
        job: null,
      };
    }
    case "fail":
      return { ...model, phase: "error", error: action.error, steps: [], status: model.status ? { ...model.status, running: false } : null };
    case "dismiss":
      return model.phase === "done" || model.phase === "error" ? { ...model, phase: "offer", error: null } : model;
  }
}

/** Generate is off while a run goes (and while its question is open). */
export function canGenerate(model: ExamplesView): boolean {
  return model.phase !== "running" && model.phase !== "confirm";
}

/** What the confirmation lists: the plan of Spec 18 section 8.2, grouped by what it makes. */
export const WHAT_IT_CREATES: readonly { label: string; value: string }[] = [
  { label: "Alphas", value: "4 demo alphas: demo_momentum, demo_reversion, demo_trend, demo_blend" },
  { label: "Data", value: "1 simulated dataset, example_sim: 8 symbols, daily, 2021 to 2024, made on this PC" },
  { label: "Runs", value: "4 backtests and 1 comparison of demo_trend, raw and risk-managed" },
  { label: "Optimizations", value: "2: train and test for demo_momentum, walk-forward for demo_reversion" },
  { label: "Book", value: "a two-leg example book, long stocks hedged by a short future, on two simulated profiles and the dataset example_fut" },
  { label: "Agents", value: "the department research and 3 agents from templates; they are created, not started" },
  { label: "Guide", value: "EXAMPLES.md in your home folder: what was made and how to open it" },
];
