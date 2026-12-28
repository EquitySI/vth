import { botCommandsList, botSecretsList } from "../../api/bot-commands";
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
  scheduleRunLog,
  scheduleRuns,
  scheduleShow,
  schedulerStatus,
  schedulesBoard,
  schedulesList,
  schedulesPauseAll,
  schedulesResumeAll,
  type RunInfo as ApiRunInfo,
  type ScheduleDetail as ApiScheduleDetail,
  type ScheduleEditInput,
  type ScheduleInfo as ApiScheduleInfo,
  type ScheduleState,
  type TriggerInput as ApiTriggerInput,
} from "../../api/schedules";
import { isReady } from "../../components/chat/harness";
import { apiError, type ApiError } from "../../design/contract/common";
import {
  LOG_LINES,
  type BotCommand,
  type RunInfo,
  type RunsBoard,
  type ScheduleDetail,
  type ScheduleInput,
  type ScheduleItem,
  type ScheduleProblem,
  type SchedulesApi,
  type SchedulesView,
  type TriggerInput,
} from "../../design/contract/schedules";
import { toErrorView } from "../shared/resource";
import { registerLine, secretLine } from "./format";
import { ON_MAIN } from "./node";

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
  if (input.command !== null && input.command !== base.command) {
    changes.command = input.command;
  }
  if (input.command !== null && input.on !== base.on) {
    changes.on = input.on;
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

/** A schedule as the screens read it: its bot's name, and the kind an agent schedule's answer leaves out. */
const itemOf = (item: ApiScheduleInfo, bots: readonly { id: string; name: string }[]): ScheduleItem => ({
  ...item,
  bot_name: nameOf(bots, item.bot_id),
  kind: item.kind ?? "agent",
  command: item.command ?? null,
  on: item.on ?? ON_MAIN,
  prompt: item.prompt ?? "",
});

const runOf = <T extends ApiRunInfo>(run: T): T & RunInfo => ({
  ...run,
  kind: run.kind ?? "agent",
  exit_code: run.exit_code ?? null,
  has_log: Boolean(run.log) && run.status !== "running",
  node_id: run.node_id ?? null,
  job_id: run.job_id ?? null,
});

/** A bot's registered commands, each secret with whether it is stored. A device that may not list the names of the
 * secrets still reads the commands. */
async function commandsOf(bot: string): Promise<BotCommand[]> {
  const [list, stored] = await Promise.all([
    botCommandsList(bot),
    botSecretsList(bot).then(
      (secrets) => secrets.names,
      () => null,
    ),
  ]);
  const secrets = (names: readonly string[]) => names.map((name) => ({ name, set: stored === null ? null : stored.includes(name) }));
  return list.items.map((item) => ({ ...item, secret_env: secrets(item.secret_env), secret_out: secrets(item.secret_out) }));
}

/** What stops every run of a command schedule before its program starts, in the order a run checks it (Spec 32 section 8.11). */
export function problemOf(bot: string, name: string, command: BotCommand | null): ScheduleProblem | null {
  if (command === null) {
    return { code: "COMMAND_NOT_FOUND", message: `The command ${name} is not registered any more. Every run fails before it starts.`, fix: null };
  }
  if (command.state === "changed") {
    return { code: "COMMAND_CHANGED", message: command.problem ?? "The script changed since you registered it. Every run fails before it starts.", fix: registerLine(bot, command) };
  }
  const missing = command.secret_env.find((secret) => secret.set === false);
  return missing ? { code: "SECRET_MISSING", message: `${missing.name} is not set. Every run fails before it starts.`, fix: secretLine(bot, missing.name) } : null;
}

/** The registered command of a schedule and what stops it. A list that cannot be read is said on the card; the rest of
 * the schedule still shows. */
async function registeredOf(bot: string, name: string | null): Promise<Pick<ScheduleDetail, "registered" | "registered_error" | "problem">> {
  if (name === null) {
    return { registered: null, registered_error: null, problem: null };
  }
  try {
    const registered = (await commandsOf(bot)).find((command) => command.name === name) ?? null;
    return { registered, registered_error: null, problem: problemOf(bot, name, registered) };
  } catch (error) {
    return { registered: null, registered_error: toErrorView(asScreenError(error)).message, problem: null };
  }
}

const detailOf = (state: ScheduleState): ApiScheduleDetail => {
  if (state.scope !== "one") {
    throw apiError("SCHEDULE_INVALID", "The command answered no schedule.");
  }
  return state.schedule;
};

export function createSchedulesApi(): SchedulesApi {
  const detailNamed = async (detail: ApiScheduleDetail): Promise<ScheduleDetail> => {
    const [bots, registered] = await Promise.all([botNames(), registeredOf(detail.bot_id, detail.command ?? null)]);
    return { ...itemOf(detail, bots), next_runs: detail.next_runs, ...registered };
  };
  return {
    list: (filters, signal) =>
      guard(async (): Promise<SchedulesView> => {
        signal?.throwIfAborted();
        const [list, bots] = await Promise.all([
          schedulesList({ ...(filters.bot ? { bot: filters.bot } : {}), ...(filters.status === "all" ? {} : { status: filters.status }) }),
          botNames(),
        ]);
        const items: ScheduleItem[] = list.items.map((item) => itemOf(item, bots));
        return { scheduler: list.scheduler, items, total: list.total, bots };
      }),
    show: (botId, id) => guard(async () => detailNamed(await scheduleShow(botId, id))),
    runs: (botId, id) => guard(async () => scheduleRuns(botId, id, { limit: RUNS_OF_ONE }).then((runs) => ({ ...runs, items: runs.items.map(runOf), schedule_id: runs.schedule_id ?? id }))),
    board: (range, botId, status) =>
      guard(async (): Promise<RunsBoard> => {
        const [board, bots] = await Promise.all([
          schedulesBoard(range, { ...(botId ? { bot: botId } : {}), ...(status ? { status } : {}) }),
          botNames(),
        ]);
        return { ...board, runs: board.runs.map(runOf), bots };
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
        return runOf(final.data as ApiRunInfo);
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
            ...(input.command === null ? { prompt: input.prompt } : { command: input.command, ...(input.on === ON_MAIN ? {} : { on: input.on }) }),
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
    commands: (botId) => guard(() => commandsOf(botId)),
    log: (botId, runId) => guard(async () => ({ run_id: runId, lines: (await scheduleRunLog(botId, runId, LOG_LINES)).lines })),
    // Runs start from this page only (Run now streams to its end): nothing reports one that started elsewhere.
    subscribe: () => () => undefined,
  };
}
