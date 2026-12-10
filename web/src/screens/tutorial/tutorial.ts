import type { TutorialProgress, TutorialStepId } from "../../design/contract/tutorial";

// What the Tutorial holds: the steps the person ticked. The first step not ticked is the next one, so that is
// worked out, never stored. The order of the steps is the order of `ORDER`, whatever order they were ticked in.

export const ORDER: readonly TutorialStepId[] = ["download", "alpha", "backtest", "compare", "paper"];

export type StepStatus = "done" | "next" | "todo";

export type TutorialAction = { type: "tick"; id: TutorialStepId; done: boolean } | { type: "reset" };

/** The steps ticked, in the order of the steps and without repeats; an id that is not a step is dropped. */
export function normalized(progress: TutorialProgress): TutorialProgress {
  return { done: ORDER.filter((id) => progress.done.includes(id)) };
}

export function tutorialReducer(progress: TutorialProgress, action: TutorialAction): TutorialProgress {
  switch (action.type) {
    case "tick": {
      const without = progress.done.filter((id) => id !== action.id);
      return normalized({ done: action.done ? [...without, action.id] : without });
    }
    case "reset":
      return { done: [] };
  }
}

/** The step to do now: the first one not ticked, or null when all are. */
export function nextStep(progress: TutorialProgress): TutorialStepId | null {
  return ORDER.find((id) => !progress.done.includes(id)) ?? null;
}

export function statusOf(progress: TutorialProgress, id: TutorialStepId): StepStatus {
  if (progress.done.includes(id)) {
    return "done";
  }
  return nextStep(progress) === id ? "next" : "todo";
}

export function doneCount(progress: TutorialProgress): number {
  return normalized(progress).done.length;
}

export const STATUS_WORDS: Record<StepStatus, string> = { done: "Done", next: "Next", todo: "To do" };
