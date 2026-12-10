import type { ExamplesView } from "../../design/contract/overview";
import { examplesReducer, initialExamples, type ExamplesAction } from "./examples";

// Generate examples is a job: it goes on when the person leaves the screen, so where it stands is kept outside any
// screen. Home and Generate examples read the same flow, and a screen opened mid-run shows the steps so far.

export type FlowAction = ExamplesAction | { type: "reset" };

export interface ExamplesFlowStore {
  get: () => ExamplesView | null;
  subscribe: (listener: () => void) => () => void;
  dispatch: (action: FlowAction) => void;
  /** The generate that is on its way, from the press to its end: a second press takes this one, never a second job. */
  pending: Promise<void> | null;
}

export function createFlowStore(): ExamplesFlowStore {
  let view: ExamplesView | null = null;
  const listeners = new Set<() => void>();
  const store: ExamplesFlowStore = {
    get: () => view,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    dispatch: (action) => {
      const next = action.type === "reset" ? null : examplesReducer(view ?? initialExamples(), action);
      if (next !== view) {
        view = next;
        listeners.forEach((listener) => listener());
      }
    },
    pending: null,
  };
  return store;
}

/** The flow of this window. */
export const examplesFlow = createFlowStore();
