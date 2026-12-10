import type { BuilderModel } from "./model";
import type { BuilderMemory } from "./StrategyBuilder";

// What the address does not hold (the Combine settings, the filters) stays while the app runs, so Back returns to it.

let draft: BuilderModel | null = null;

export const builderMemory: BuilderMemory = {
  read: () => draft,
  write: (model) => {
    draft = model;
  },
};

/** Forget the draft: a new session of the app, or a test, starts from none. */
export function forgetBuilderDraft(): void {
  draft = null;
}
