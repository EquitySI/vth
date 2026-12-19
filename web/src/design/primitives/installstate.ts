// The one value an install row is drawn from (install in place, UX11-19), and the pure machine that moves it. Every
// place that installs a plugin where it is used (Datasets, Profiles, Add account, the venues, Optimize) and the change
// dialog of the Plugins page keep one of these per change, so every state it can be in is a state of the machine.
//
//   idle -> preparing -> confirm -> running -> done
//              |  ^                   |  \
//              v  |                   v   v
//             pair (asking,         failed cancelled
//             wrong, expired,         |
//             locked)                 v (Retry) preparing
//   idle -> refused (this page cannot install: the command to run at the PC's terminal)
//   preparing -> error (the call failed) -> (Retry) preparing
//
// The pairing is the server's (`session/pair` prints a code on the terminal that runs `vth serve`, `session/confirm`
// takes it once): the code the person types lives in this state only while they type, and every try empties it. A
// running change can be cancelled until it is installing: the server then answers `too_late` and the row says so.

/** The stages of the change job, in order (`ChangeStage`). */
export const INSTALL_STAGES = ["resolve", "inspect", "stage", "check", "install", "verify"] as const;
export type InstallStageId = (typeof INSTALL_STAGES)[number];

/** The words of a stage on the stepper, and in the sentence beside the bar. */
export const STAGE_SHORT: Record<InstallStageId, string> = {
  resolve: "Resolve",
  inspect: "Inspect",
  stage: "Stage",
  check: "Check",
  install: "Install",
  verify: "Verify",
};

export const STAGE_LONG: Record<InstallStageId, string> = {
  resolve: "Resolve the version and its commit",
  inspect: "Inspect the files and the manifest",
  stage: "Stage the files",
  check: "Check that the package loads",
  install: "Install",
  verify: "Verify what was installed",
};

export interface InstallLog {
  /** The time as the log shows it (`10:00:04`); none when the job gives none. */
  at?: string | undefined;
  text: string;
  error?: boolean | undefined;
}

export interface InstallProgressView {
  stage: InstallStageId;
  /** 0 to 100. */
  percent: number;
  /** Newest last. */
  log: readonly InstallLog[];
}

/** What the confirm block shows before anything runs. */
export interface InstallConfirmView {
  /** `vector-trading-connectors 1.2.0` */
  installs: string;
  /** The repository, no scheme. */
  from: string;
  permissions: readonly string[];
  /** What it may reach, as its manifest lists it (`https://host`, `wss://host` or a bare host of a package). */
  hosts: readonly string[];
  /** A Python package runs code with the person's rights. */
  runsCode: boolean;
}

/** `wrong`: the code was not right (tries are left). `expired`: its 2 minutes ended. `locked`: five wrong tries voided
 * it. An expired or locked code needs a new one from the terminal. */
export type PairProblem = "wrong" | "expired" | "locked";

/** Whether a running change can still be stopped: `open`, `requested` (it stops at its next stage) or `too_late` (it is
 * installing; the server refused the cancel). */
export type CancelState = "open" | "requested" | "too_late";

export type InstallState =
  | { step: "idle" }
  /** The page must be paired first. `asking`: the server is printing a code on its terminal. */
  | { step: "pair"; code: string; problem: PairProblem | null; busy: boolean; asking: boolean; triesLeft: number | null }
  /** `prepare` is on its way. */
  | { step: "preparing"; paired: boolean }
  | { step: "confirm"; confirm: InstallConfirmView; busy: boolean; paired: boolean }
  | { step: "running"; progress: InstallProgressView; cancel: CancelState }
  /** It worked; `restart` says what must restart before it loads ("" for nothing). */
  | { step: "done"; progress: InstallProgressView; restart: string }
  | { step: "failed"; progress: InstallProgressView; error: string }
  /** A cancel stopped it before it installed: nothing changed. */
  | { step: "cancelled"; progress: InstallProgressView }
  | { step: "refused"; reason: string; command: string }
  | { step: "error"; message: string };

export type InstallStep = InstallState["step"];

export type InstallEvent =
  | { type: "press" }
  | { type: "needPair" }
  /** The code is on the terminal now. */
  | { type: "asked" }
  /** Ask the terminal for a new code (one expired or was voided). */
  | { type: "askAgain" }
  | { type: "code"; value: string }
  | { type: "pairing" }
  | { type: "pairFailed"; problem: PairProblem; triesLeft?: number | null | undefined }
  | { type: "paired" }
  | { type: "prepared"; confirm: InstallConfirmView }
  | { type: "confirm" }
  | { type: "started"; progress: InstallProgressView }
  | { type: "progress"; progress: InstallProgressView }
  | { type: "cancelJob" }
  | { type: "cancelRefused"; tooLate: boolean }
  | { type: "succeeded"; progress: InstallProgressView; restart: string }
  | { type: "failed"; progress: InstallProgressView; error: string }
  | { type: "cancelled"; progress: InstallProgressView }
  | { type: "refused"; reason: string; command: string }
  | { type: "error"; message: string }
  | { type: "cancel" }
  | { type: "close" }
  | { type: "retry" };

export const IDLE: InstallState = { step: "idle" };

/** A pairing code: 8 characters of Crockford base32 (no I, L, O or U), as the terminal prints it. */
export const PAIR_CODE_LENGTH = 8;
export const cleanCode = (value: string): string =>
  value
    .toUpperCase()
    .replace(/[^0-9ABCDEFGHJKMNPQRSTVWXYZ]/g, "")
    .slice(0, PAIR_CODE_LENGTH);
export const codeComplete = (code: string): boolean => code.length === PAIR_CODE_LENGTH;

/** The panel under the row is open: every state but idle and preparing. */
export const panelOpen = (state: InstallState): boolean => state.step !== "idle" && state.step !== "preparing";

/** Something runs that the person waits for. */
export const isWorking = (state: InstallState): boolean =>
  state.step === "preparing" || state.step === "running" || (state.step === "confirm" && state.busy) || (state.step === "pair" && (state.busy || state.asking));

const clampProgress = (progress: InstallProgressView): InstallProgressView => ({ ...progress, percent: Math.max(0, Math.min(100, Math.round(progress.percent))) });

const freshPair = (asking: boolean): InstallState => ({ step: "pair", code: "", problem: null, busy: false, asking, triesLeft: null });

/** The next state. An event that does not fit the state changes nothing. */
export function installReducer(state: InstallState, event: InstallEvent): InstallState {
  switch (event.type) {
    case "press":
      return state.step === "idle" ? { step: "preparing", paired: false } : state;
    case "needPair":
      return state.step === "preparing" || state.step === "idle" ? freshPair(true) : state;
    case "asked":
      return state.step === "pair" ? { ...state, asking: false } : state;
    case "askAgain":
      return state.step === "pair" && !state.busy ? freshPair(true) : state;
    case "code":
      return state.step === "pair" && !state.busy ? { ...state, code: cleanCode(event.value), problem: state.problem === "wrong" ? null : state.problem } : state;
    case "pairing":
      return state.step === "pair" && codeComplete(state.code) && !state.busy && !state.asking && state.problem !== "expired" && state.problem !== "locked"
        ? { ...state, busy: true }
        : state;
    case "pairFailed":
      return state.step === "pair" ? { ...state, busy: false, code: "", problem: event.problem, triesLeft: event.problem === "wrong" ? (event.triesLeft ?? null) : null } : state;
    case "paired":
      return state.step === "pair" ? { step: "preparing", paired: true } : state;
    case "prepared":
      return state.step === "preparing" ? { step: "confirm", confirm: event.confirm, busy: false, paired: state.paired } : state;
    case "confirm":
      return state.step === "confirm" && !state.busy ? { ...state, busy: true } : state;
    case "started":
      return state.step === "confirm" && state.busy ? { step: "running", progress: clampProgress(event.progress), cancel: "open" } : state;
    case "progress":
      return state.step === "running" ? { ...state, progress: clampProgress(event.progress) } : state;
    case "cancelJob":
      return state.step === "running" && state.cancel === "open" ? { ...state, cancel: "requested" } : state;
    case "cancelRefused":
      return state.step === "running" ? { ...state, cancel: event.tooLate ? "too_late" : "open" } : state;
    case "succeeded":
      return state.step === "running" || (state.step === "confirm" && state.busy)
        ? { step: "done", progress: clampProgress({ ...event.progress, percent: 100 }), restart: event.restart }
        : state;
    case "failed":
      return state.step === "running" || (state.step === "confirm" && state.busy) ? { step: "failed", progress: clampProgress(event.progress), error: event.error } : state;
    case "cancelled":
      return state.step === "running" ? { step: "cancelled", progress: clampProgress(event.progress) } : state;
    case "refused":
      return state.step === "idle" || state.step === "preparing" || state.step === "pair" ? { step: "refused", reason: event.reason, command: event.command } : state;
    case "error":
      return state.step === "preparing" || (state.step === "confirm" && state.busy) || state.step === "pair" ? { step: "error", message: event.message } : state;
    case "cancel":
      return (state.step === "pair" || state.step === "confirm") && !state.busy ? IDLE : state;
    case "close":
      return state.step === "done" || state.step === "failed" || state.step === "cancelled" || state.step === "refused" || state.step === "error" ? IDLE : state;
    case "retry":
      return state.step === "failed" || state.step === "error" || state.step === "cancelled" ? { step: "preparing", paired: false } : state;
  }
}

/** The stepper's steps for a progress: the stages before are done, the stage is current (or failed), the rest are next. */
export function stagesOf(progress: InstallProgressView, failed = false, done = false): { id: InstallStageId; state: "done" | "current" | "todo" | "failed" }[] {
  const at = INSTALL_STAGES.indexOf(progress.stage);
  return INSTALL_STAGES.map((id, index) => ({
    id,
    state: done || index < at ? "done" : index === at ? (failed ? "failed" : "current") : "todo",
  }));
}

/** "Step 3 of 6: Stage the files". */
export function stageText(stage: InstallStageId): string {
  return `Step ${INSTALL_STAGES.indexOf(stage) + 1} of ${INSTALL_STAGES.length}: ${STAGE_LONG[stage]}`;
}

/** A stage the job names, or the first one before it names any. */
export const stageOf = (stage: string | null | undefined): InstallStageId =>
  (INSTALL_STAGES as readonly string[]).includes(stage ?? "") ? (stage as InstallStageId) : "resolve";
