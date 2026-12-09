// The data of the Tutorial (Spec 16 section 18.30, S-33, PC only). The steps are static content shipped with
// the web build: the tutorial sends no command, so it has no loading, empty or error state. What the person
// has done is the only thing it remembers, on the device, like the workspace session (Spec 16 section 14.7).

export type TutorialStepId = "download" | "alpha" | "backtest" | "compare" | "paper";

/** What the person says about a step. The first step not done is shown as next, so that is not stored. */
export type TutorialStatus = "todo" | "done";

export interface TutorialStep {
  id: TutorialStepId;
  title: string;
  /** What the step is for, in one sentence. */
  summary: string;
  /** What to do, one instruction per line. */
  how: string[];
  /** What the person sees when it worked. */
  result: string;
  /** The same step in a terminal. */
  command: string;
  /** The real screen that does it. */
  address: string;
  /** The button that opens it: "Open Download data". */
  open: string;
  /** A second way in, for the person with nothing to start from. */
  help: { label: string; address: string } | null;
}

/** The steps the person ticked off, in the order of the steps. Stored on the device under `vt-tutorial`. */
export interface TutorialProgress {
  done: TutorialStepId[];
}

/** GAP: Spec 16 section 18.30 says the content is static and gives no type; the progress is the screen's only
 * state, so the data contract names it. The steps ship with the screen; the prototype keeps the progress in
 * memory, the port stores it like `vt-workspace`. */
export interface TutorialApi {
  progress: () => TutorialProgress;
  save: (progress: TutorialProgress) => void;
}
