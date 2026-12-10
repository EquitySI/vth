import { botsList } from "../../api/bots";
import { ApiError as CliApiError } from "../../api/cli";
import { chatHarnessesList } from "../../api/chat";
import {
  scheduleAdd,
  scheduleDelete,
  scheduleEdit,
  schedulePause,
  schedulePreview,
  scheduleResume,
  scheduleRun,
  scheduleRuns,
  scheduleShow,
  schedulerStatus,
  schedulesBoard,
  schedulesList,
  schedulesPauseAll,
  schedulesResumeAll,
  type ScheduleDetail as ApiScheduleDetail,
  type ScheduleEditInput,
  type ScheduleInfo as ApiScheduleInfo,
  type ScheduleState,
  type TriggerInput as ApiTriggerInput,
} from "../../api/schedules";
import { isReady } from "../../components/chat/harness";
import { apiError, type ApiError } from "../../design/contract/common";
import type {
  RunInfo,
  RunsBoard,
  ScheduleDetail,
  ScheduleInput,
  ScheduleItem,
  SchedulesApi,
  SchedulesView,
  TriggerInput,
} from "../../design/contract/schedules";

// The design's `SchedulesApi` over the calls of `web/src/api/`: what the screens ask, in the commands of Spec 32
// section 12.2. A bot's name comes from `bots list` (the list answers ids only), and an error of the CLI becomes the
// error the screens show. Nothing here is mock data.

/** The runs listed on one schedule's page (Spec 16 section 18.23). */
export const RUNS_OF_ONE = 20;

const DAY_NAMES = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const MONDAY_FIRST = [1, 2, 3, 4, 5, 6, 0];

/** `mon,wed`: the days of a weekly repeat, Monday first, as `--days` takes them. */
export function daysText(days: readonly number[]): string {
  return MONDAY_FIRST.filter((day) => days.includes(day))
    .map((day) => DAY_NAMES[day])
    .join(",");
}

/** What the form says about when, as the options of `add`, `edit` and `preview` (Spec 32 section 10.2). */
export function triggerOptions(trigger: TriggerInput): ApiTriggerInput {
  if (trigger.kind === "once") {
    return { at: trigger.at, tz: trigger.timezone };
  }
  if (trigger.kind === "interval") {
    return { every: trigger.every };
  }
  return {
    repeat: trigger.repeat,
    time: trigger.time,
    ...(trigger.repeat === "weekly" ? { days: daysText(trigger.days) } : {}),
    ...(trigger.repeat === "monthly" && trigger.month_day !== null ? { monthDay: trigger.month_day } : {}),
    tz: trigger.timezone,
  };
}

const sameTrigger = (a: TriggerInput | null, b: TriggerInput | null): boolean => JSON.stringify(a) === JSON.stringify(b);

/** The options of `edit`: only what changed from `base`, the input the form was opened with. Null when nothing did. */
export function changesOf(input: ScheduleInput, base: ScheduleInput): ScheduleEditInput | null {
  const changes: ScheduleEditInput = {};
  if (input.name !== base.name) {
    changes.name = input.name;
  }
  if (input.prompt !== base.prompt) {
    changes.prompt = input.prompt;
  }
  if (input.trigger !== null && !sameTrigger(input.trigger, base.trigger)) {
    changes.trigger = triggerOptions(input.trigger);
  }
  if (input.harness !== base.harness) {
    if (input.harness === null) {
      changes.clearHarness = true;
    } else {
      changes.harness = input.harness;
    }
  }
  if (input.misfire !== base.misfire) {
    changes.misfire = input.misfire;
  }
  if (input.catchup !== base.catchup) {
    changes.catchup = input.catchup;
  }
  if (input.timeout !== base.timeout) {
    changes.timeout = input.timeout;
  }
  return Object.keys(changes).length === 0 ? null : changes;
}

/** The error of a call as the screens show it. */
export function asScreenError(error: unknown): ApiError | unknown {
  if (error instanceof CliApiError) {
    return apiError(error.kind, error.message, { problems: error.problems.map((message) => ({ field: "", message })), command: "bots schedules" });
  }
  if (error instanceof Error && error.name === "ApiError") {
    return error;
  }
  return apiError("NETWORK", "Cannot reach the PC.", { retryable: true });
}

async function guard<T>(call: () => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (error) {
    throw asScreenError(error);
  }
}

async function botNames(): Promise<{ id: string; name: string }[]> {
  return (await botsList()).items.map((bot) => ({ id: bot.id, name: bot.name }));
}

const nameOf = (bots: readonly { id: string; name: string }[], id: string): string => bots.find((bot) => bot.id === id)?.name ?? id;

const withName = <T extends ApiScheduleInfo>(item: T, bots: readonly { id: string; name: string }[]): T & { bot_name: string } => ({
  ...item,
  bot_name: nameOf(bots, item.bot_id),
});

const detailOf = (state: ScheduleState): ApiScheduleDetail => {
  if (state.scope !== "one") {
    throw apiError("SCHEDULE_INVALID", "The command answered no schedule.");
  }
  return state.schedule;
};

export function createSchedulesApi(): SchedulesApi {
  const detailNamed = async (detail: ApiScheduleDetail): Promise<ScheduleDetail> => withName(detail, await botNames());
  return {
    list: (filters, signal) =>
      guard(async (): Promise<SchedulesView> => {
        signal?.throwIfAborted();
        const [list, bots] = await Promise.all([
          schedulesList({ ...(filters.bot ? { bot: filters.bot } : {}), ...(filters.status === "all" ? {} : { status: filters.status }) }),
          botNames(),
        ]);
        const items: ScheduleItem[] = list.items.map((item) => withName(item, bots));
        return { scheduler: list.scheduler, items, total: list.total, bots };
      }),
    show: (botId, id) => guard(async () => detailNamed(await scheduleShow(botId, id))),
    runs: (botId, id) => guard(async () => scheduleRuns(botId, id, { limit: RUNS_OF_ONE }).then((runs) => ({ ...runs, schedule_id: runs.schedule_id ?? id }))),
    board: (range, botId, status) =>
      guard(async (): Promise<RunsBoard> => {
        const [board, bots] = await Promise.all([
          schedulesBoard(range, { ...(botId ? { bot: botId } : {}), ...(status ? { status } : {}) }),
          botNames(),
        ]);
        return { ...board, bots };
      }),
    pause: (botId, id) => guard(async () => detailNamed(detailOf(await schedulePause(botId, id)))),
    resume: (botId, id) => guard(async () => detailNamed(detailOf(await scheduleResume(botId, id)))),
    pauseAll: () => guard(async () => ({ scheduler_enabled: (await schedulesPauseAll()).scheduler_enabled })),
    resumeAll: () => guard(async () => ({ scheduler_enabled: (await schedulesResumeAll()).scheduler_enabled })),
    run: (botId, id, signal) =>
      guard(async (): Promise<RunInfo> => {
        const handle = await scheduleRun(botId, id, () => undefined);
        signal?.addEventListener("abort", () => handle.cancel(), { once: true });
        const final = await handle.done;
        if (!final.ok || final.data === undefined) {
          throw new CliApiError(final.error?.code ?? "ERROR", final.error?.message ?? "The run failed.", final.error?.details?.problems ?? []);
        }
        return final.data as RunInfo;
      }),
    remove: (botId, id) =>
      guard(async () => {
        await scheduleDelete(botId, id);
        return { bot_id: botId, id, deleted: true as const };
      }),
    save: (input, base) =>
      guard(async () => {
        if (base !== null && input.id !== null) {
          const changes = changesOf(input, base);
          if (changes === null) {
            return detailNamed(await scheduleShow(input.bot, input.id));
          }
          return detailNamed(await scheduleEdit(input.bot, input.id, changes));
        }
        const defaults = { misfire: "run-once", catchup: "6h", timeout: "30m" };
        return detailNamed(
          await scheduleAdd({
            bot: input.bot,
            name: input.name,
            prompt: input.prompt,
            trigger: input.trigger === null ? {} : triggerOptions(input.trigger),
            ...(input.harness ? { harness: input.harness } : {}),
            ...(input.misfire !== defaults.misfire ? { misfire: input.misfire } : {}),
            ...(input.catchup !== defaults.catchup ? { catchup: input.catchup } : {}),
            ...(input.timeout !== defaults.timeout ? { timeout: input.timeout } : {}),
            ...(input.paused ? { paused: true } : {}),
          }),
        );
      }),
    preview: (trigger) =>
      guard(async () => {
        const preview = await schedulePreview(triggerOptions(trigger));
        return { trigger_text: preview.trigger_text, fires_per_day: preview.fires_per_day, next_runs: preview.next_runs };
      }),
    status: () => guard(() => schedulerStatus()),
    harnesses: () => guard(async () => (await chatHarnessesList()).filter(isReady).map((harness) => harness.name)),
    // Runs start from this page only (Run now streams to its end): nothing reports one that started elsewhere.
    subscribe: () => () => undefined,
  };
}
