import type { ErrorView } from "../../design/contract/common";
import {
  NO_SCHEDULE_FILTERS,
  type BotCommand,
  type Repeat,
  type ScheduleDetail,
  type ScheduleInput,
  type ScheduleKind,
  type SchedulePreview,
  type SchedulesFilters,
  type TriggerInput,
} from "../../design/contract/schedules";
import { localInZone } from "./format";
import { ON_MAIN, lockedToMain } from "./node";
import { NO_NODES, type NodesState } from "./RunsOnField";

// The state of the Schedules page that is not data: the filters, how many rows are shown, the confirmations, and
// the New and Edit form. The form asks for no id (the command makes it from the name, D-130), the trigger is Once,
// Every or Repeats (a cron trigger is shown read only, D-133), and the next runs are previewed before Save is allowed
// (Spec 16 section 18.23).

export const PAGE = 50;
export const PROMPT_LIMIT = 8000;
/** The shortest interval (Spec 32 section 7). */
export const MIN_INTERVAL_MINUTES = 5;

/** `cron` is the read only kind of a trigger made at the terminal or by a bot; the form never offers it. */
export type TriggerKind = "once" | "interval" | "repeat" | "cron";
export type EveryUnit = "m" | "h";

export interface PreviewState {
  status: "idle" | "loading" | "ok" | "error";
  text: string;
  times: string[];
  message: string;
}

export const NO_PREVIEW: PreviewState = { status: "idle", text: "", times: [], message: "" };

/** The registered commands of the form's bot, read when What runs is Command. */
export interface CommandsState {
  status: "idle" | "loading" | "ok" | "error";
  items: BotCommand[];
  message: string;
}

export const NO_COMMANDS: CommandsState = { status: "idle", items: [], message: "" };

export interface ScheduleFormState {
  mode: "add" | "edit";
  /** What runs: an agent task or a registered command. Fixed once the schedule exists. */
  scheduleKind: ScheduleKind;
  bot: string;
  /** The schedule being edited; empty for a new one. */
  id: string;
  name: string;
  prompt: string;
  /** The name of the picked command; empty while none is. */
  command: string;
  commands: CommandsState;
  /** Counts the presses of Check again, each of which reads the commands anew. */
  commandReads: number;
  /** `main`, or the node id of the worker the command runs on. */
  on: string;
  /** The main and its workers, read when What runs is Command. */
  nodes: NodesState;
  kind: TriggerKind;
  at: string;
  timezone: string;
  every: string;
  unit: EveryUnit;
  repeat: Repeat;
  /** `08:00`. */
  time: string;
  /** 0 (Sunday) to 6. */
  weekdays: number[];
  monthDay: string;
  /** The words of a cron trigger (`Cron 0 9 * * 1-5 (UTC)`), shown read only. */
  cron: string;
  /** What the form was opened with, so Edit sends only what changed; null for a new schedule. */
  base: ScheduleInput | null;
  harness: string;
  misfire: "run-once" | "skip";
  catchup: string;
  timeout: string;
  paused: boolean;
  advanced: boolean;
  preview: PreviewState;
  problems: { field: string; message: string }[];
  refusal: string | null;
  sending: boolean;
}

export function emptyForm(bot: string, timezone: string): ScheduleFormState {
  return {
    mode: "add",
    scheduleKind: "agent",
    bot,
    id: "",
    name: "",
    prompt: "",
    command: "",
    commands: NO_COMMANDS,
    commandReads: 0,
    on: ON_MAIN,
    nodes: NO_NODES,
    kind: "repeat",
    at: "",
    timezone,
    every: "30",
    unit: "m",
    repeat: "weekdays",
    time: "08:00",
    weekdays: [1],
    monthDay: "1",
    cron: "",
    base: null,
    harness: "",
    misfire: "run-once",
    catchup: "6h",
    timeout: "30m",
    paused: false,
    advanced: false,
    preview: NO_PREVIEW,
    problems: [],
    refusal: null,
    sending: false,
  };
}

/** The form of a schedule being edited: its trigger put back into the fields it was made from. */
export function formOf(detail: ScheduleDetail): ScheduleFormState {
  const base = emptyForm(detail.bot_id, "UTC");
  const trigger = detail.trigger;
  const common = {
    ...base,
    mode: "edit" as const,
    scheduleKind: detail.kind,
    id: detail.id,
    name: detail.name,
    prompt: detail.prompt,
    command: detail.command ?? "",
    on: detail.on,
    harness: detail.harness ?? "",
    misfire: detail.misfire,
    catchup: `${detail.catchup_minutes % 60 === 0 ? detail.catchup_minutes / 60 : detail.catchup_minutes}${detail.catchup_minutes % 60 === 0 ? "h" : "m"}`,
    timeout: `${detail.timeout_minutes}m`,
    paused: !detail.enabled,
  };
  let form: ScheduleFormState;
  if (trigger.kind === "once") {
    form = { ...common, kind: "once", at: localInZone(trigger.at, trigger.timezone), timezone: trigger.timezone };
  } else if (trigger.kind === "cron") {
    form = { ...common, kind: "cron", cron: detail.trigger_text, timezone: trigger.timezone };
  } else if (trigger.kind === "repeat") {
    form = {
      ...common,
      kind: "repeat",
      repeat: trigger.repeat,
      time: trigger.time,
      weekdays: trigger.days.length > 0 ? trigger.days : base.weekdays,
      monthDay: String(trigger.month_day ?? 1),
      timezone: trigger.timezone,
    };
  } else {
    const unit: EveryUnit = trigger.minutes % 60 === 0 ? "h" : "m";
    form = { ...common, kind: "interval", every: String(trigger.minutes / (unit === "h" ? 60 : 1)), unit };
  }
  return { ...form, base: inputOfForm(form) };
}

export function everyMinutes(form: Pick<ScheduleFormState, "every" | "unit">): number | null {
  const count = Number(form.every);
  if (!Number.isInteger(count) || count <= 0) {
    return null;
  }
  return count * (form.unit === "h" ? 60 : 1);
}

/** What the trigger fields say, or null while they are not complete (no preview is asked for then). */
export function triggerOfForm(form: ScheduleFormState): TriggerInput | null {
  if (form.kind === "once") {
    return /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(form.at.trim()) && form.timezone.trim() !== ""
      ? { kind: "once", at: form.at.trim(), timezone: form.timezone.trim() }
      : null;
  }
  if (form.kind === "repeat") {
    const monthDay = Number(form.monthDay);
    const complete =
      /^([01]\d|2[0-3]):[0-5]\d$/.test(form.time.trim()) &&
      form.timezone.trim() !== "" &&
      (form.repeat !== "weekly" || form.weekdays.length > 0) &&
      (form.repeat !== "monthly" || (Number.isInteger(monthDay) && monthDay >= 1 && monthDay <= 31));
    return complete
      ? {
          kind: "repeat",
          repeat: form.repeat,
          time: form.time.trim(),
          days: form.repeat === "weekly" ? [...form.weekdays].sort((a, b) => a - b) : [],
          month_day: form.repeat === "monthly" ? monthDay : null,
          timezone: form.timezone.trim(),
        }
      : null;
  }
  if (form.kind === "cron") {
    return null;
  }
  return everyMinutes(form) === null ? null : { kind: "interval", every: `${form.every}${form.unit}` };
}

/** Why the picked command cannot be saved: none is picked, it is gone, or its script changed. */
function commandProblem(form: ScheduleFormState): string | null {
  const { status, items } = form.commands;
  if (status === "ok" && items.length === 0) {
    return "Register a command on your terminal first.";
  }
  const picked = items.find((command) => command.name === form.command);
  if (form.command === "" || (status === "ok" && !picked)) {
    return "Pick the command it runs.";
  }
  return picked?.state === "changed" ? "Its script changed since it was registered: register it again first." : null;
}

export function formProblems(form: ScheduleFormState): { field: string; message: string }[] {
  const problems: { field: string; message: string }[] = [];
  if (form.mode === "add" && form.bot === "") {
    problems.push({ field: "bot", message: "Pick the agent that runs it." });
  }
  if (form.name.trim() === "") {
    problems.push({ field: "name", message: "Give the schedule a name." });
  }
  if (form.scheduleKind === "command") {
    const command = commandProblem(form);
    if (command !== null) {
      problems.push({ field: "command", message: command });
    }
  } else if (form.prompt.trim() === "") {
    problems.push({ field: "prompt", message: "Write what the agent should do." });
  } else if (form.prompt.length > PROMPT_LIMIT) {
    problems.push({ field: "prompt", message: `Use at most ${PROMPT_LIMIT.toLocaleString("en-US")} characters.` });
  }
  const minutes = everyMinutes(form);
  if (form.kind === "cron") {
    // Kept as it is: the form sends no trigger for it.
  } else if (form.kind === "interval" && minutes !== null && minutes < MIN_INTERVAL_MINUTES) {
    problems.push({ field: "trigger", message: `An interval is at least ${MIN_INTERVAL_MINUTES} minutes.` });
  } else if (triggerOfForm(form) === null) {
    problems.push({ field: "trigger", message: "Say when it runs." });
  } else if (form.preview.status === "error") {
    problems.push({ field: "trigger", message: form.preview.message });
  }
  return problems;
}

/** What Save sends. A cron trigger is not sent: the schedule keeps it unless the person picked another kind. */
export function inputOfForm(form: ScheduleFormState): ScheduleInput | null {
  const trigger = triggerOfForm(form);
  if (trigger === null && form.kind !== "cron") {
    return null;
  }
  const command = form.scheduleKind === "command";
  const picked = form.commands.items.find((one) => one.name === form.command) ?? null;
  return {
    bot: form.bot,
    id: form.mode === "edit" ? form.id : null,
    name: form.name.trim(),
    scheduleKind: form.scheduleKind,
    // `--command` refuses a prompt and a harness: what was typed before the switch to Command is not sent.
    prompt: command ? "" : form.prompt,
    command: command ? form.command : null,
    // A command that stays on the main is sent there, whatever was picked before it.
    on: command && lockedToMain(picked) === null ? form.on : ON_MAIN,
    trigger,
    harness: command || form.harness === "" ? null : form.harness,
    misfire: form.misfire,
    catchup: form.catchup.trim() || "6h",
    timeout: form.timeout.trim() || "30m",
    paused: form.paused,
  };
}

export type Confirm = { kind: "pause-all" } | { kind: "resume-all" };

export interface SchedulesUi {
  filters: SchedulesFilters;
  limit: number;
  confirm: Confirm | null;
  form: ScheduleFormState | null;
  /** A request of the page runs (Pause all, Resume all). */
  busy: boolean;
  /** The row (`<bot>:<id>`) whose Run now is running. */
  running: string | null;
  /** An answer that refused, verbatim. */
  refusal: ErrorView | null;
}

export const initialSchedulesUi: SchedulesUi = { filters: NO_SCHEDULE_FILTERS, limit: PAGE, confirm: null, form: null, busy: false, running: null, refusal: null };

export type SchedulesAction =
  | { type: "filter"; change: Partial<SchedulesFilters> }
  | { type: "more" }
  | { type: "ask"; confirm: Confirm }
  | { type: "cancel" }
  | { type: "busy" }
  | { type: "run"; key: string }
  | { type: "ran" }
  | { type: "done" }
  | { type: "refused"; error: ErrorView }
  | { type: "dismiss" }
  | { type: "openForm"; form: ScheduleFormState }
  | { type: "field"; change: Partial<ScheduleFormState> }
  | { type: "preview"; preview: PreviewState }
  | { type: "commands"; commands: CommandsState }
  | { type: "nodes"; nodes: NodesState }
  | { type: "sending" }
  | { type: "formRefused"; error: ErrorView }
  | { type: "closeForm" };

function editForm(ui: SchedulesUi, change: (form: ScheduleFormState) => ScheduleFormState): SchedulesUi {
  return ui.form ? { ...ui, form: change(ui.form) } : ui;
}

export function schedulesReducer(ui: SchedulesUi, action: SchedulesAction): SchedulesUi {
  switch (action.type) {
    case "filter": {
      return { ...ui, filters: { ...ui.filters, ...action.change }, limit: PAGE };
    }
    case "more":
      return { ...ui, limit: ui.limit + PAGE };
    case "ask":
      return { ...ui, confirm: action.confirm, refusal: null };
    case "cancel":
      return { ...ui, confirm: null };
    case "busy":
      return { ...ui, busy: true, refusal: null };
    case "run":
      return { ...ui, running: action.key, refusal: null };
    case "ran":
      return { ...ui, running: null };
    case "done":
      return { ...ui, busy: false, confirm: null };
    case "refused":
      return { ...ui, busy: false, running: null, confirm: null, refusal: action.error };
    case "dismiss":
      return { ...ui, refusal: null };
    case "openForm":
      return { ...ui, form: action.form };
    case "field":
      return editForm(ui, (form) => ({ ...form, ...action.change, problems: [], refusal: null }));
    case "preview":
      return editForm(ui, (form) => ({ ...form, preview: action.preview }));
    case "commands":
      return editForm(ui, (form) => ({ ...form, commands: action.commands }));
    case "nodes":
      return editForm(ui, (form) => ({ ...form, nodes: action.nodes }));
    case "sending":
      return editForm(ui, (form) => ({ ...form, sending: true, problems: [], refusal: null }));
    case "formRefused":
      return editForm(ui, (form) => ({ ...form, sending: false, problems: action.error.problems, refusal: action.error.message }));
    case "closeForm":
      return { ...ui, form: null };
  }
}

export function previewOk(preview: SchedulePreview): PreviewState {
  return { status: "ok", text: preview.trigger_text, times: preview.next_runs, message: "" };
}

/** Whether the filters leave every schedule in. */
export function isFiltered(filters: SchedulesFilters): boolean {
  return filters.bot !== null || filters.status !== "all";
}

/** The counts of the subtitle: how many schedules, and how many of them are active. */
export function countsText(items: readonly { status: string }[]): string {
  const active = items.filter((item) => item.status === "active").length;
  return `${items.length} ${items.length === 1 ? "schedule" : "schedules"} · ${active} active`;
}
