import type { SlotChoice, SlotGate, SlotGateName, SlotGatePart, SlotRecord, SlotRun, SlotSource } from "../../api/liveSlot";
import type { ErrorView } from "../../design/contract/common";
import type { AssignPreview, Environment } from "../../design/contract/strategies";
import { plural } from "../shared/format";
import { dayText } from "../strategy-shared/words";
import { shortBarTime } from "./versions";

// The Run slot of an account (`live slot`): its words, its rules and the change flow's state. An account runs one
// strategy version; an alpha runs as a saved strategy of one member. A change is `strategies assign` (a preview, then
// `--confirm` with its id) and a stop `strategies unassign`: every gate the account asks for, and no path without them.

export type RunSource = SlotSource | "portfolio";

export const SOURCE_WORD: Record<RunSource, string> = { alpha: "Alpha", strategy: "Strategy", portfolio: "Portfolio" };

export const GATE_NAME: Record<SlotGateName, string> = {
  reproduce: "Reproduce",
  paper: "Paper",
  bars: "Decided bars",
  sandbox: "Sandbox",
  holdout: "Holdout look",
};

/** "9 of 14 days". */
export const partText = (part: SlotGatePart) => `${part.done} of ${part.total} ${part.unit}`;

/** What a gate has: "9 of 14 days", "5 of 7 days and 6 of 10 fills", or its yes and no. */
export function gateProgress(gate: SlotGate): string {
  if (gate.parts.length > 0) {
    return gate.parts.map(partText).join(" and ");
  }
  if (gate.gate === "reproduce") {
    return gate.ok ? "Reproduced" : "Not reproduced";
  }
  return gate.ok ? "Looked at" : "Not looked at";
}

/** Passed, In progress (a part has counted something) or Not started. */
export type GateState = "passed" | "partial" | "none";
export const gateState = (gate: SlotGate): GateState => (gate.ok ? "passed" : gate.parts.some((part) => part.done > 0) ? "partial" : "none");

export const gatesPassed = (gates: readonly SlotGate[]) => gates.filter((gate) => gate.ok).length;
export const gatesText = (gates: readonly SlotGate[]) => `${gatesPassed(gates)} of ${gates.length}`;
/** Every gate the account asks for has passed: a sandbox account asks for two, a live account for five. */
export const gatesReady = (gates: readonly SlotGate[]) => gates.length > 0 && gates.every((gate) => gate.ok);

const lowerFirst = (text: string) => `${text.charAt(0).toLowerCase()}${text.slice(1)}`;

/** The gates still open, in words: "Paper 9 of 14 days; Holdout look not looked at". */
export function openGatesText(gates: readonly SlotGate[]): string {
  return gates
    .filter((gate) => !gate.ok)
    .map((gate) => `${GATE_NAME[gate.gate]} ${lowerFirst(gateProgress(gate))}`)
    .join("; ");
}

/** The mode an account runs in: a live account sends real orders, a sandbox account the venue's sandbox. */
export const modeWord = (environment: Environment) => (environment === "LIVE" ? "Live" : "Sandbox");
export const modeSentence = (environment: Environment) =>
  environment === "LIVE" ? "Live: real orders, within the account's limits" : "Sandbox: orders go to the venue's sandbox, no real money";

/** Why the account cannot take the pick yet, in words; null when every gate passed. */
export function lockText(gates: readonly SlotGate[], environment: Environment): string | null {
  if (gatesReady(gates)) {
    return null;
  }
  const open = openGatesText(gates);
  return environment === "LIVE" ? `A live account takes it once every gate has passed: ${open}.` : `A sandbox account takes it once every gate has passed: ${open}.`;
}

/** "mom_demo (mom_demo_solo@2)" for an alpha, "crypto_core@3" for a strategy. */
export const slotName = (slot: Pick<SlotRun, "source" | "name" | "strategy">) => (slot.source === "strategy" ? slot.strategy : `${slot.name} (${slot.strategy})`);
export const choiceName = (choice: Pick<SlotChoice, "source" | "name" | "assign">) =>
  choice.source === "strategy" ? (choice.assign ?? choice.name) : choice.assign ? `${choice.name} (${choice.assign})` : choice.name;

/** "BTCUSDT", "BTCUSDT, ETHUSDT", "BTCUSDT, ETHUSDT, SOLUSDT +2": symbols are names, so no word of ours is in it. */
export function symbolsText(symbols: readonly string[]): string {
  if (symbols.length === 0) {
    return "No bar decided yet";
  }
  return symbols.length <= 4 ? symbols.join(", ") : `${symbols.slice(0, 3).join(", ")} +${symbols.length - 3}`;
}

/** "Assigned 17 Dec 10:42 by web:trader, preview ap_4f2a91c07d3e58b6, gates 5 of 5". */
export function recordText(record: SlotRecord | null): string {
  return record
    ? `Assigned ${shortBarTime(record.at)} by ${record.by}, preview ${record.preview_id}, gates ${record.gates_passed} of ${record.gates_total}`
    : "No record of its assignment was found.";
}

export const sinceText = (iso: string) => `${dayText(iso)}, ${shortBarTime(iso).split(" ").pop() ?? ""}`;
export const signalTimeText = (iso: string) => shortBarTime(iso);

/** The one line that says what a single alpha is. No chain of three objects is ever drawn. */
export const ALONE_NOTE = "An alpha runs on its own, as a saved strategy of one member. Strategies are for combining several.";

/** "Runs alpha mom_demo (mom_demo_solo@2)": what runs. */
export const slotSentence = (slot: Pick<SlotRun, "source" | "name" | "strategy">) => `Runs ${SOURCE_WORD[slot.source].toLowerCase()} ${slotName(slot)}`;

/** "Next: nothing, from 18 Dec 07:00" or "Next: crypto_core@4, from ...": a change confirmed for a later bar. */
export function pendingText(pending: { strategy: string | null; version: number | null; effective_from: string } | null): string | null {
  if (!pending) {
    return null;
  }
  const what = pending.strategy === null ? "nothing (stopped)" : `${pending.strategy}@${pending.version ?? ""}`;
  return `Next: ${what}, from the bar that closes at ${shortBarTime(pending.effective_from)}`;
}

// --------------------------------------------------------------------------------------------- the change flow

export type ChangeStep = "source" | "pick" | "target" | "mode" | "review";
export const CHANGE_STEPS: readonly ChangeStep[] = ["source", "pick", "target", "mode", "review"];

export const STEP_NAME: Record<ChangeStep, string> = {
  source: "Run source",
  pick: "Pick",
  target: "Target",
  mode: "Mode",
  review: "Review",
};

export type ChangePhase = "editing" | "assigning" | "assigned" | "failed";

export interface ChangeUi {
  step: ChangeStep;
  source: RunSource;
  query: string;
  /** The name of the pick. */
  picked: string | null;
  typed: string;
  phase: ChangePhase;
  failure: ErrorView | null;
  /** The confirmed preview. */
  done: AssignPreview | null;
}

export type ChangeAction =
  | { type: "source"; source: RunSource }
  | { type: "query"; value: string }
  | { type: "pick"; name: string }
  | { type: "typed"; value: string }
  | { type: "go"; step: ChangeStep }
  | { type: "assign" }
  | { type: "assigned"; preview: AssignPreview }
  | { type: "failed"; error: ErrorView }
  | { type: "again" };

export const initialChange = (source: RunSource = "alpha"): ChangeUi => ({
  step: "source",
  source,
  query: "",
  picked: null,
  typed: "",
  phase: "editing",
  failure: null,
  done: null,
});

export function changeReducer(ui: ChangeUi, action: ChangeAction): ChangeUi {
  if (ui.phase === "assigning" || ui.phase === "assigned") {
    // Once it is on its way or done, nothing else is edited.
    return action.type === "assigned" && ui.phase === "assigning"
      ? { ...ui, phase: "assigned", done: action.preview }
      : action.type === "failed" && ui.phase === "assigning"
        ? { ...ui, phase: "failed", failure: action.error }
        : ui;
  }
  switch (action.type) {
    case "source":
      return action.source === ui.source ? ui : { ...ui, source: action.source, picked: null, query: "", typed: "" };
    case "query":
      return { ...ui, query: action.value };
    case "pick":
      return action.name === ui.picked ? ui : { ...ui, picked: action.name, typed: "" };
    case "typed":
      return { ...ui, typed: action.value };
    case "go":
      return { ...ui, step: action.step, phase: "editing", failure: null };
    case "assign":
      return { ...ui, phase: "assigning", failure: null };
    case "assigned":
    case "failed":
      return ui;
    case "again":
      return { ...ui, phase: "editing", failure: null, step: "review" };
  }
}

export const nextStep = (step: ChangeStep): ChangeStep => CHANGE_STEPS[Math.min(CHANGE_STEPS.indexOf(step) + 1, CHANGE_STEPS.length - 1)] ?? step;
export const previousStep = (step: ChangeStep): ChangeStep => CHANGE_STEPS[Math.max(CHANGE_STEPS.indexOf(step) - 1, 0)] ?? step;

/** What the flow reads of the account. */
export interface RunAccount {
  key: string;
  environment: Environment;
  halted: boolean;
  currency: string;
  cash: string;
  buying_power: string;
  /** "Order 500 USDT", "Day 5,000 USDT, 20 orders". */
  limits: string[];
}

/** A live account is typed in full before a change is confirmed on it. */
export const needsAccountTyped = (account: Pick<RunAccount, "environment">) => account.environment === "LIVE";

/** Whether a pick can be taken at all: it names a saved version and is not research only. */
export const choosable = (choice: SlotChoice) => choice.assign !== null && !choice.research_only;

/** Whether the step is done, so Next is on. The review also needs its preview: `previewOk`. */
export function stepReady(step: ChangeStep, ui: ChangeUi, choice: SlotChoice | null, account: RunAccount, previewOk = false): boolean {
  switch (step) {
    case "source":
      // A portfolio has no route in the engine; it can be looked at and not taken.
      return ui.source !== "portfolio";
    case "pick":
      return choice !== null && choosable(choice);
    case "target":
      return choice !== null && choosable(choice);
    case "mode":
      return choice !== null && choosable(choice) && gatesReady(choice.gates);
    case "review":
      return (
        choice !== null &&
        choosable(choice) &&
        !account.halted &&
        gatesReady(choice.gates) &&
        previewOk &&
        (!needsAccountTyped(account) || ui.typed === account.key)
      );
  }
}

/** Why Next is off, in words; null when it is on. */
export function stepBlockedText(step: ChangeStep, ui: ChangeUi, choice: SlotChoice | null, account: RunAccount): string | null {
  switch (step) {
    case "source":
      return ui.source === "portfolio" ? "A portfolio is not available yet: the engine has no portfolio to run." : null;
    case "pick":
      return choice === null ? "Choose one to go on." : choice.research_only ? "Research only: cannot run on an account." : choice.assign === null ? "No saved version of it alone: fit and save one first." : null;
    case "target":
      return null;
    case "mode":
      return choice === null ? null : lockText(choice.gates, account.environment);
    case "review":
      return account.halted ? `${account.key} is halted: resume it before you change what it runs.` : null;
  }
}

export const stepOfText = (step: ChangeStep) => `Step ${CHANGE_STEPS.indexOf(step) + 1} of ${CHANGE_STEPS.length}`;

const pct = (value: number | null) => (value === null ? "-" : `${(value * 100).toFixed(1)}%`);

/** The newest backtest or out-of-sample figures of a pick, in one line. */
export const choiceMetricsText = (choice: SlotChoice): string => {
  const sharpe = choice.metrics.sharpe_ratio === null ? "-" : choice.metrics.sharpe_ratio.toFixed(2);
  return `Sharpe ratio ${sharpe}, return ${pct(choice.metrics.total_return)}, drawdown ${pct(choice.metrics.max_drawdown)}, win rate ${pct(choice.metrics.win_rate)}`;
};

export const membersWord = (choice: Pick<SlotChoice, "source" | "members">) => (choice.source === "alpha" ? "One alpha" : plural(choice.members, "alpha"));

/** "Runs strategy crypto_core@3 on fake:e2e" : what the review asks to confirm. */
export const reviewSentence = (choice: SlotChoice, account: Pick<RunAccount, "key">) =>
  `Run ${SOURCE_WORD[choice.source].toLowerCase()} ${choiceName(choice)} on ${account.key}`;
