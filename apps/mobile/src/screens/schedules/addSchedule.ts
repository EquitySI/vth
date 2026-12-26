import type { ScheduleWhen } from "../../api/argv";
import type { ScheduleInfo, SchedulePreviewInfo } from "../../api/types";
import { ApiError } from "../../design/contract/common";
import { utf8Length } from "../agents/memory";
import { HYPHEN } from "../agents/page";
import { formatCount } from "../shared/format";
import { failureOf, type Outcome, type Tap } from "../shared/tap";
import { keyOf } from "./appSchedules";
import type { NewSchedule, SchedulesClient, SchedulesData } from "./client";

// New schedule: an agent, its task and when it runs. The computer works out the next runs of the time that is in the form;
// one that runs more than 24 times a day is added only after a question.

/** The most a task holds. */
export const TASK_LIMIT = 8_000;
export const TASK_BYTES = 32_768;
export const NAME_LIMIT = 64;
export const MIN_INTERVAL_MINUTES = 5;
/** More runs a day than this ask first (D-87). */
export const MOST_RUNS_A_DAY = 24;
/** The next runs are asked for this long after the last change of the time. */
export const PREVIEW_MS = 400;

export type WhenKind = "once" | "interval" | "repeat";
export type Repeat = "daily" | "weekdays" | "weekly" | "monthly";
export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
export type Day = (typeof DAYS)[number];

export type Preview =
  | { is: "none" }
  | { is: "loading" }
  /** The answer for the time `of`. */
  | { is: "known"; of: string; info: SchedulePreviewInfo }
  | { is: "refused"; text: string };

export interface ScheduleForm {
  agent: string;
  name: string;
  task: string;
  kind: WhenKind;
  at: string;
  every: string;
  unit: "m" | "h";
  repeat: Repeat;
  time: string;
  days: readonly Day[];
  monthDay: string;
  zone: string;
  paused: boolean;
  preview: Preview;
  tried: boolean;
  /** The question before a schedule that runs often is open. */
  asking: boolean;
  sending: boolean;
  failure: { open: boolean; text: string } | null;
}

export const emptyForm = (agent: string, zone: string): ScheduleForm => ({
  agent,
  name: "",
  task: "",
  kind: "repeat",
  at: "",
  every: "30",
  unit: "m",
  repeat: "weekdays",
  time: "08:00",
  days: ["mon"],
  monthDay: "1",
  zone,
  paused: false,
  preview: { is: "none" },
  tried: false,
  asking: false,
  sending: false,
  failure: null,
});

type WhenFields = Pick<ScheduleForm, "kind" | "at" | "every" | "unit" | "repeat" | "time" | "days" | "monthDay" | "zone">;

/** The interval in minutes; null while it is no whole number. */
function minutesOf({ every, unit }: Pick<ScheduleForm, "every" | "unit">): number | null {
  return /^[1-9]\d{0,4}$/.test(every.trim()) ? Number(every) * (unit === "h" ? 60 : 1) : null;
}

/** When it runs, as the computer takes it; null while the form does not say it. */
export function whenOf(form: WhenFields): ScheduleWhen | null {
  const tz = form.zone.trim();
  if (form.kind === "interval") {
    const minutes = minutesOf(form);
    return minutes === null || minutes < MIN_INTERVAL_MINUTES ? null : { every: `${form.every.trim()}${form.unit}` };
  }
  if (!/^[A-Za-z][A-Za-z0-9_+/-]*$/.test(tz)) {
    return null;
  }
  if (form.kind === "once") {
    const at = form.at.trim();
    return /^\d{4}-\d{2}-\d{2} ([01]\d|2[0-3]):[0-5]\d$/.test(at) ? { at, tz } : null;
  }
  const time = form.time.trim();
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) {
    return null;
  }
  if (form.repeat === "weekly") {
    const days = DAYS.filter((day) => form.days.includes(day));
    return days.length === 0 ? null : { repeat: "weekly", time, days: days.join(","), tz };
  }
  if (form.repeat === "monthly") {
    return /^([1-9]|[12]\d|3[01])$/.test(form.monthDay.trim()) ? { repeat: "monthly", time, "month-day": form.monthDay.trim(), tz } : null;
  }
  return { repeat: form.repeat, time, tz };
}

/** What a preview is about: the exact time in the form. */
export const whenKey = (when: ScheduleWhen | null): string => (when === null ? "" : JSON.stringify(when));

/** The answer of the computer for the time that is in the form now; null while there is none. */
export function previewOf(form: ScheduleForm): SchedulePreviewInfo | null {
  const { preview } = form;
  return preview.is === "known" && preview.of === whenKey(whenOf(form)) ? preview.info : null;
}

export interface FormProblems {
  agent?: string;
  name?: string;
  task?: string;
  when?: string;
}

export function problemsOf(form: ScheduleForm): FormProblems {
  const problems: FormProblems = {};
  const name = form.name.trim();
  const task = form.task.trim();
  if (form.agent === "") {
    problems.agent = "Pick the agent that runs it.";
  }
  if (name === "") {
    problems.name = "Give the schedule a name.";
  } else if (name.startsWith("-")) {
    problems.name = HYPHEN;
  } else if (name.length > NAME_LIMIT) {
    problems.name = `Use at most ${NAME_LIMIT} characters.`;
  }
  if (task === "") {
    problems.task = "Write what the agent should do.";
  } else if (form.task.length > TASK_LIMIT || utf8Length(form.task) > TASK_BYTES) {
    problems.task = `Use at most ${formatCount(TASK_LIMIT)} characters.`;
  }
  if (whenOf(form) === null) {
    const minutes = form.kind === "interval" ? minutesOf(form) : null;
    problems.when = minutes !== null && minutes < MIN_INTERVAL_MINUTES ? `An interval is at least ${MIN_INTERVAL_MINUTES} minutes.` : "Say when it runs.";
  } else if (form.preview.is === "refused") {
    problems.when = form.preview.text;
  }
  return problems;
}

export type NextStep = { is: "fix" } | { is: "wait" } | { is: "ask"; runs: number } | { is: "send"; schedule: NewSchedule; text: string };

/** What a press of Create does, or the Yes of the question (`said`). Nothing goes out before the computer has said how often
 * the time in the form runs, and nothing that runs more than 24 times a day without a Yes. */
export function nextStep(form: ScheduleForm, said: boolean): NextStep {
  const when = whenOf(form);
  if (Object.keys(problemsOf(form)).length > 0 || when === null) {
    return { is: "fix" };
  }
  const info = previewOf(form);
  if (info === null) {
    return { is: "wait" };
  }
  if (info.fires_per_day > MOST_RUNS_A_DAY && !said) {
    return { is: "ask", runs: info.fires_per_day };
  }
  return { is: "send", schedule: { agent: form.agent, name: form.name.trim(), task: form.task, when, paused: form.paused }, text: info.trigger_text };
}

/** "This runs 288 times a day. Add it?" */
export const oftenText = (runs: number): string => `This runs ${formatCount(runs)} times a day. Add it?`;

/** The schedules that say what this one would: the same agent, name, task and time. */
const madeOf = (data: SchedulesData, { agent, name, task }: NewSchedule, text: string) =>
  data.items.filter((item) => item.bot_id === agent && item.name === name && item.prompt?.trim() === task.trim() && item.trigger_text === text);

const refused = (message: string): ApiError => new ApiError({ code: "NOT_ASKED", message, problems: [], retryable: false, command: null });

/** Adds the schedule once. After a lost answer it is looked for; `again` says that the answer before was lost, so one that
 * came through late is found first and no second one is made. */
export function addSchedule(tap: Tap, client: Pick<SchedulesClient, "list" | "add">, { schedule, text }: Extract<NextStep, { is: "send" }>, again: boolean): Promise<Outcome<Pick<ScheduleInfo, "bot_id" | "id">> | null> {
  return tap("add", async (id) => {
    const before = await client.list().catch(() => {
      throw refused("The computer did not answer, so it was not asked.");
    });
    const [late] = again ? madeOf(before, schedule, text) : [];
    if (late) {
      return late;
    }
    try {
      return await client.add(schedule, id);
    } catch (error) {
      if (failureOf(error).is === "refused") {
        throw error;
      }
      const after = await client.list().catch(() => null);
      const known = new Set(before.items.map(keyOf));
      const made = after && madeOf(after, schedule, text).find((item) => !known.has(keyOf(item)));
      if (made) {
        return made;
      }
      throw error;
    }
  });
}
