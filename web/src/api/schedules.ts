/** API client for `vth bots schedules` commands (Spec 32, sections 10 and 12.2). */

import { type CliEvent, flag, opt, run, stream } from "./cli";
import type { StreamHandle } from "./transport";
import type {
  BoardRange,
  RunStatus,
  ScheduleAddInput,
  ScheduleDeleteResult,
  ScheduleDetail,
  ScheduleEditInput,
  SchedulePreview,
  ScheduleRunLog,
  ScheduleSaveResult,
  SchedulesList,
  SchedulesRuns,
  ScheduleState,
  SchedulesBoard,
  ScheduleStatus,
  SchedulerConfig,
  SchedulerStatus,
  TriggerInput,
} from "./schedules-types";

export * from "./schedules-types";

/** The option that says when (Spec 32 section 10.2): `--at`, `--every`, `--cron`, or `--repeat` with its time and days. */
const triggerArgs = (trigger?: TriggerInput): string[] => {
  if (!trigger) return [];
  if (trigger.at !== undefined) return ["--at", trigger.at];
  if (trigger.every !== undefined) return ["--every", trigger.every];
  if (trigger.cron !== undefined) return ["--cron", trigger.cron];
  if (trigger.repeat !== undefined) {
    return [
      "--repeat",
      trigger.repeat,
      ...opt("time", trigger.time),
      ...opt("days", trigger.days),
      ...opt("month-day", trigger.monthDay),
    ];
  }
  return [];
};

const triggerOptionArgs = (trigger?: TriggerInput): string[] => [
  ...triggerArgs(trigger),
  ...opt("tz", trigger?.tz),
];

/** `vth bots schedules list [<bot_id>] [--department D] [--status S]` */
export async function schedulesList(filter?: {
  bot?: string;
  department?: string;
  status?: ScheduleStatus | "all";
}): Promise<SchedulesList> {
  const argv = [
    "bots",
    "schedules",
    "list",
    ...opt("department", filter?.department),
    ...opt("status", filter?.status),
  ];
  if (filter?.bot) argv.push("--", filter.bot);
  return run<SchedulesList>(argv);
}

/** `vth bots schedules show <bot_id> <schedule_id>` */
export async function scheduleShow(bot: string, id: string): Promise<ScheduleDetail> {
  return run<ScheduleDetail>(["bots", "schedules", "show", "--", bot, id]);
}

/** `vth bots schedules add <bot_id> [<schedule_id>] - [options]`; without an id the command makes it from the name. With
 * `command` it takes no prompt: no `-` and nothing on standard input. */
export async function scheduleAdd(input: ScheduleAddInput): Promise<ScheduleSaveResult> {
  const argv = [
    "bots",
    "schedules",
    "add",
    ...opt("name", input.name),
    ...opt("command", input.command),
    ...opt("on", input.on),
    ...triggerOptionArgs(input.trigger),
    ...opt("harness", input.harness),
    ...opt("model", input.model),
    ...opt("reasoning", input.reasoning),
    ...opt("misfire", input.misfire),
    ...opt("catchup", input.catchup),
    ...opt("timeout", input.timeout),
    ...flag("paused", input.paused),
    ...flag("dry-run", input.dryRun),
    "--",
    input.bot,
    ...(input.id ? [input.id] : []),
  ];
  if (input.command !== undefined) return run<ScheduleSaveResult>(argv);
  argv.push("-");
  return run<ScheduleSaveResult>(argv, input.prompt);
}

/** `vth bots schedules edit <bot_id> <schedule_id> [options] [-]` */
export async function scheduleEdit(
  bot: string,
  id: string,
  input: ScheduleEditInput,
): Promise<ScheduleSaveResult> {
  const argv = [
    "bots",
    "schedules",
    "edit",
    ...opt("name", input.name),
    ...opt("command", input.command),
    ...opt("on", input.on),
    ...triggerOptionArgs(input.trigger),
    ...opt("harness", input.harness),
    ...opt("model", input.model),
    ...opt("reasoning", input.reasoning),
    ...opt("misfire", input.misfire),
    ...opt("catchup", input.catchup),
    ...opt("timeout", input.timeout),
    ...flag("clear-harness", input.clearHarness),
    ...flag("clear-model", input.clearModel),
    ...flag("clear-reasoning", input.clearReasoning),
    ...flag("dry-run", input.dryRun),
    "--",
    bot,
    id,
  ];
  if (input.prompt !== undefined) argv.push("-");
  return run<ScheduleSaveResult>(argv, input.prompt);
}

/** `vth bots schedules pause <bot_id> <schedule_id>` */
export async function schedulePause(bot: string, id: string): Promise<ScheduleState> {
  return run<ScheduleState>(["bots", "schedules", "pause", "--", bot, id]);
}

/** `vth bots schedules resume <bot_id> <schedule_id>` */
export async function scheduleResume(bot: string, id: string): Promise<ScheduleState> {
  return run<ScheduleState>(["bots", "schedules", "resume", "--", bot, id]);
}

/** `vth bots schedules pause --all` */
export async function schedulesPauseAll(): Promise<ScheduleState> {
  return run<ScheduleState>(["bots", "schedules", "pause", "--all"]);
}

/** `vth bots schedules resume --all` */
export async function schedulesResumeAll(): Promise<ScheduleState> {
  return run<ScheduleState>(["bots", "schedules", "resume", "--all"]);
}

/** `vth bots schedules delete <bot_id> <schedule_id>` */
export async function scheduleDelete(bot: string, id: string): Promise<ScheduleDeleteResult> {
  return run<ScheduleDeleteResult>(["bots", "schedules", "delete", "--", bot, id]);
}

/** `vth bots schedules run <bot_id> <schedule_id>` (streaming; the gateway stream carries the events) */
export async function scheduleRun(
  bot: string,
  id: string,
  onEvent: (e: CliEvent) => void,
): Promise<StreamHandle> {
  return stream(["bots", "schedules", "run", "--", bot, id], onEvent);
}

/** `vth bots schedules runs <bot_id> [<schedule_id>] [--limit N] [--status S]` */
export async function scheduleRuns(
  bot: string,
  id?: string,
  options?: { limit?: number; status?: RunStatus },
): Promise<SchedulesRuns> {
  const argv = [
    "bots",
    "schedules",
    "runs",
    ...opt("limit", options?.limit ?? 50),
    ...opt("status", options?.status),
    "--",
    bot,
  ];
  if (id) argv.push(id);
  return run<SchedulesRuns>(argv);
}

/** `vth bots schedules log <bot_id> <run_id> --tail N`: the last lines of a command run. */
export async function scheduleRunLog(bot: string, runId: string, tail: number): Promise<ScheduleRunLog> {
  return run<ScheduleRunLog>(["bots", "schedules", "log", ...opt("tail", tail), "--", bot, runId]);
}

/** `vth bots schedules preview (--at T | --every D | --repeat R --time HH:MM [--days L] [--month-day N] | --cron E) [--tz Z] [--count N]` */
export async function schedulePreview(
  trigger: TriggerInput,
  count = 5,
): Promise<SchedulePreview> {
  return run<SchedulePreview>([
    "bots",
    "schedules",
    "preview",
    ...triggerOptionArgs(trigger),
    ...opt("count", count),
  ]);
}

/** `vth bots schedules board [--range 24h|7d] [--bot B] [--status S]`: the runs of every schedule and the fire times to come. */
export async function schedulesBoard(
  range: BoardRange = "24h",
  filter?: { bot?: string; status?: RunStatus },
): Promise<SchedulesBoard> {
  return run<SchedulesBoard>([
    "bots",
    "schedules",
    "board",
    ...opt("range", range),
    ...opt("bot", filter?.bot),
    ...opt("status", filter?.status),
  ]);
}

/** `vth bots schedules status` */
export async function schedulerStatus(): Promise<SchedulerStatus> {
  return run<SchedulerStatus>(["bots", "schedules", "status"]);
}

/** `vth bots schedules config [--max-concurrent N] [--timezone Z]` */
export async function schedulerConfig(input?: {
  maxConcurrent?: number;
  timezone?: string;
}): Promise<SchedulerConfig> {
  return run<SchedulerConfig>([
    "bots",
    "schedules",
    "config",
    ...opt("max-concurrent", input?.maxConcurrent),
    ...opt("timezone", input?.timezone),
  ]);
}
