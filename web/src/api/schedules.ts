/** API client for `vth bots schedules` commands (Spec 32, sections 10 and 12.2). */

import { type CliEvent, flag, opt, run, stream } from "./cli";
import type { StreamHandle } from "./transport";
import type {
  RunStatus,
  ScheduleAddInput,
  ScheduleDeleteResult,
  ScheduleDetail,
  ScheduleEditInput,
  SchedulePreview,
  ScheduleSaveResult,
  SchedulesList,
  SchedulesRuns,
  ScheduleState,
  ScheduleStatus,
  SchedulerConfig,
  SchedulerStatus,
  TriggerInput,
} from "./schedules-types";

export * from "./schedules-types";

const triggerArgs = (trigger?: TriggerInput): string[] => {
  if (!trigger) return [];
  if (trigger.at !== undefined) return ["--at", trigger.at];
  if (trigger.every !== undefined) return ["--every", trigger.every];
  if (trigger.cron !== undefined) return ["--cron", trigger.cron];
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

/** `vth bots schedules add <bot_id> <schedule_id> - [options]` */
export async function scheduleAdd(input: ScheduleAddInput): Promise<ScheduleSaveResult> {
  const argv = [
    "bots",
    "schedules",
    "add",
    ...opt("name", input.name),
    ...triggerOptionArgs(input.trigger),
    ...opt("session", input.session),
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
    input.id,
    "-",
  ];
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
    ...triggerOptionArgs(input.trigger),
    ...opt("session", input.session),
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

/** `vth bots schedules preview (--at T | --every D | --cron E) [--tz Z] [--count N]` */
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
