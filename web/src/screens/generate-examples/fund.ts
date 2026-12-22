import type {
  ExampleEvent,
  ExampleFund,
  ExampleItem,
  ExampleItemKind,
  ExampleItemState,
  ExampleStatus,
  ExampleStep,
  ExampleStepState,
} from "../../design/contract/settings";
import type { StatusTone, StepState } from "../../design/primitives";
import { plural } from "../shared/format";

// The example fund's pure rules (Spec 18 sections 8.6 to 8.9): the share of a job, what the person has to do at the
// terminal, what an undo removes and the words of every state. The Settings Examples tab and the first-run welcome draw
// from these. The steps' labels and every reason are the server's.

/** Drawn for a credential that is set. It is the same whatever the credential is: its value never reaches the page. */
export const SECRET_MASK = "••••••••";

/** The reason of an item or a step that was there already. */
const ALREADY = "already there";

const ENDED: readonly ExampleStepState[] = ["done", "skipped", "needs_secret", "failed"];

export const endedCount = (steps: readonly ExampleStep[]): number => steps.filter((step) => ENDED.includes(step.state)).length;

/** 0 to 1: the share of the steps that have ended. */
export const progressShare = (status: ExampleStatus): number => endedCount(status.steps) / status.total;

export const currentStep = (status: ExampleStatus): ExampleStep | null => status.steps.find((step) => step.state === "running") ?? null;

export const firstFailed = (status: ExampleStatus): ExampleStep | null => status.steps.find((step) => step.state === "failed") ?? null;

/** Whether a setup or an undo runs now: this page's, another window's or the terminal's. */
export const isRunning = (status: ExampleStatus): boolean => status.phase === "running" || status.phase === "undoing";

/** The accounts that wait for the person: a secret or a one-time code. */
export const itemsThatNeedYou = (items: readonly ExampleItem[]): ExampleItem[] =>
  items.filter((item) => item.state === "needs_secret" || item.state === "needs_otp");

/** What an undo removes: only what the setup made and nobody changed since, as the server says. */
export const undoPlan = (items: readonly ExampleItem[]): ExampleItem[] => items.filter((item) => item.owned);

const isUndo = (status: ExampleStatus): boolean => status.job?.kind === "undo";

// ---- a job that runs ----

/** The status the page draws the moment a job starts, before its first event. */
export function startedStatus(status: ExampleStatus, fund: ExampleFund, kind: "setup" | "undo", now: string): ExampleStatus {
  const labels = kind === "setup" ? fund.steps : fund.undo_steps;
  return {
    ...status,
    phase: kind === "setup" ? "running" : "undoing",
    job: { id: "", kind, started_at: now },
    steps: labels.map((label, at) => ({ index: at + 1, label, state: "waiting", reason: null, error: null })),
    finished_at: null,
  };
}

/** One progress event over the status: its job, its step and the items it changed. */
export function applyEvent(status: ExampleStatus, event: ExampleEvent): ExampleStatus {
  return {
    ...status,
    job: status.job && { ...status.job, id: event.job_id },
    steps: status.steps.map((step) => (step.index === event.step.index ? event.step : step)),
    items: status.items.map((item) => event.items.find((one) => one.kind === item.kind && one.id === item.id) ?? item),
  };
}

// ---- words ----

/** The status chip of the example fund. */
export function phaseChip(status: ExampleStatus): { label: string; tone: StatusTone } {
  const at = currentStep(status)?.index ?? Math.min(status.total, endedCount(status.steps) + 1);
  const needs = itemsThatNeedYou(status.items).length;
  const failed = firstFailed(status);
  switch (status.phase) {
    case "not_set_up":
      return { label: "Not set up", tone: "muted" };
    case "running":
      return { label: `Setting up: ${at} of ${status.total}`, tone: "info" };
    case "undoing":
      return { label: `Removing: ${at} of ${status.total}`, tone: "info" };
    case "set_up":
      return needs > 0 ? { label: `Set up: ${plural(needs, "item needs", "items need")} you`, tone: "warning" } : { label: "Set up", tone: "success" };
    case "partial":
      return failed ? { label: `Failed at step ${failed.index}`, tone: "danger" } : { label: `Stopped at step ${at}`, tone: "warning" };
    case "undone":
      return { label: "Removed", tone: "muted" };
  }
}

/** The headline of a job: the step that runs, or how it ended. */
export function progressLine(status: ExampleStatus): string {
  const now = currentStep(status);
  const failed = firstFailed(status);
  if (now) {
    return `${isUndo(status) ? "Removing" : "Step"} ${now.index} of ${status.total}: ${now.label}`;
  }
  if (isRunning(status)) {
    return "Starting...";
  }
  if (failed) {
    return `Failed at step ${failed.index}: ${failed.label}`;
  }
  const ended = endedCount(status.steps);
  if (ended < status.total) {
    return `Stopped after ${ended} of ${status.total} steps`;
  }
  return isUndo(status) ? `Removed: all ${status.total} steps of the undo ended` : `All ${status.total} steps ended`;
}

const ITEM_WORD: Record<ExampleItemState, string> = {
  waiting: "Waiting",
  done: "Done",
  skipped: "Skipped",
  needs_secret: "Needs secret",
  needs_otp: "Needs OTP",
  not_available: "Not available",
  failed: "Failed",
};

export const ITEM_TONE: Record<ExampleItemState, StatusTone> = {
  waiting: "muted",
  done: "success",
  skipped: "muted",
  needs_secret: "warning",
  needs_otp: "warning",
  not_available: "muted",
  failed: "danger",
};

/** An item's state in words. One that waits was removed after an undo, and is only waiting while a setup runs. */
export function itemWord(item: ExampleItem, status: ExampleStatus): string {
  if (item.state === "skipped" && item.reason === ALREADY) {
    return "Skipped: already there";
  }
  if (item.state === "waiting" && status.phase !== "running") {
    return isUndo(status) ? "Removed" : "Not set up";
  }
  return ITEM_WORD[item.state];
}

/** Why an item is as it is, where its state and its command do not say it already. */
export function itemReason(item: ExampleItem): string | null {
  return (item.state === "skipped" || item.state === "waiting") && item.reason !== ALREADY ? item.reason : null;
}

export const STEP_WORD: Record<ExampleStepState, string> = {
  waiting: "Waiting",
  running: "Running",
  done: "Done",
  skipped: "Skipped",
  needs_secret: "Needs secret",
  failed: "Failed",
};

/** How a step is drawn: one that needs a secret is a skip, with its own word. */
export const STEP_LOOK: Record<ExampleStepState, StepState> = {
  waiting: "waiting",
  running: "running",
  done: "done",
  skipped: "skipped",
  needs_secret: "skipped",
  failed: "failed",
};

// ---- what may be pressed ----

/** Why Set up and Undo are off, or null when they are on. */
export function writeBlocked(status: ExampleStatus): string | null {
  if (status.busy) {
    return "Examples are being generated on this PC. Set up and Undo wait until that ends.";
  }
  return isRunning(status) ? `The ${isUndo(status) ? "undo" : "setup"} runs. Set up and Undo wait until it ends.` : null;
}

/** The buttons the tab offers. A setup that runs keeps its button, which is off until it ends (`writeBlocked`). */
export function offers(status: ExampleStatus): { setup: "first" | "again" | null; undo: boolean } {
  const undo = undoPlan(status.items).length > 0;
  if (status.phase === "not_set_up" || status.phase === "running" || status.phase === "undone") {
    return { setup: "first", undo };
  }
  return { setup: status.phase === "partial" || itemsThatNeedYou(status.items).length > 0 ? "again" : null, undo };
}

// ---- what the example holds ----

export type ItemGroupId = "departments" | "agents" | "schedules" | "strategy" | "research" | "accounts";

export interface ItemGroup {
  id: ItemGroupId;
  title: string;
  items: ExampleItem[];
}

/** The items in the tab's groups, each titled with its count. The guide is the last step's, in no group. */
export function itemGroups(items: readonly ExampleItem[]): ItemGroup[] {
  const of = (...kinds: ExampleItemKind[]) => items.filter((item) => kinds.includes(item.kind));
  const agents = of("agent");
  const missing = agents.filter((item) => item.state === "not_available").length;
  return [
    { id: "departments", title: `Departments (${of("department").length})`, items: of("department") },
    { id: "agents", title: `Agents (${agents.length - missing}; ${missing} not available)`, items: agents },
    { id: "schedules", title: `Schedules (${of("schedule").length}, paused)`, items: of("schedule") },
    { id: "strategy", title: "Strategy", items: of("strategy") },
    { id: "research", title: "Alphas, data and runs", items: of("alpha", "dataset", "run") },
    { id: "accounts", title: `Accounts (${of("account").length})`, items: of("account") },
  ];
}

const KIND_WORDS: readonly [ExampleItemKind, string, string][] = [
  ["agent", "agent", "agents"],
  ["department", "department", "departments"],
  ["schedule", "paused schedule", "paused schedules"],
  ["strategy", "strategy", "strategies"],
  ["account", "demo account", "demo accounts"],
  ["alpha", "alpha", "alphas"],
  ["dataset", "dataset", "datasets"],
  ["run", "run", "runs"],
];

/** "12 agents", "5 departments", ... of the items given, without the kinds there are none of. */
export function countsOfItems(items: readonly ExampleItem[]): string[] {
  return KIND_WORDS.map(([kind, one, many]) => [items.filter((item) => item.kind === kind).length, one, many] as const)
    .filter(([count]) => count > 0)
    .map(([count, one, many]) => plural(count, one, many));
}

/** The items the home has now. */
export const itemsThere = (items: readonly ExampleItem[]): ExampleItem[] =>
  items.filter((item) => item.state === "done" || item.state === "needs_otp" || (item.state === "skipped" && item.reason === ALREADY));

export interface FundCounts {
  agents: number;
  departments: number;
  schedules: number;
  accounts: number;
  alphas: number;
}

export const countsOf = (fund: ExampleFund): FundCounts => ({
  agents: fund.agents.filter((agent) => agent.available).length,
  departments: fund.departments.length,
  schedules: fund.schedules.length,
  accounts: fund.accounts.length,
  alphas: fund.alphas.length,
});

/** What the setup question lists, from the manifest. */
export function fundLines(fund: ExampleFund): { label: string; value: string }[] {
  const n = countsOf(fund);
  const runs = (kind: string) => fund.runs.filter((id) => id.startsWith(`${kind}-`)).length;
  const never = fund.agents.filter((agent) => !agent.available).map((agent) => agent.id);
  return [
    { label: "Team", value: `${n.agents} agents in ${n.departments} departments, created and not started; ${never.join(" and ")} are shown, never hired` },
    { label: "Schedules", value: `${n.schedules}, paused: ${fund.schedules.map((schedule) => schedule.name).join(", ")}` },
    { label: "Strategy", value: `${fund.strategy.name}, a book of ${fund.strategy.alphas.join(" and ")}` },
    {
      label: "Research",
      value: `${n.alphas} demo alphas, the simulated dataset ${fund.datasets.join(", ")}, ${runs("backtest")} backtests, ${plural(runs("compare"), "comparison")} and ${runs("optimize")} optimizations`,
    },
    { label: "Accounts", value: `${n.accounts} demo accounts: a fake venue and the Binance and DNSE sandboxes; no live account` },
    { label: "Guide", value: `${fund.guide} in your home folder: what was made and how to open it` },
  ];
}
