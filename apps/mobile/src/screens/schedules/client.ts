import { argv, type ScheduleWhen } from "../../api/argv";
import { change, read, runScheduleNow } from "../../api/bots";
import type { Transport } from "../../api/transport";
import type { BotInfo, BotsList, RunInfo, ScheduleDetail, ScheduleInfo, SchedulePreviewInfo, ScheduleState, SchedulerState, SchedulerStatus, SchedulesList, SchedulesRuns } from "../../api/types";
import { unpaired } from "../shared/refresh";

// What Schedules asks one computer and what it changes there (Spec 30 section 6.10.6). A change takes the id of the tap that
// asked for it and goes out once.

/** A schedule with the name of its agent. */
export type ScheduleRow = ScheduleInfo & { bot_name: string };

export interface SchedulesData {
  scheduler: SchedulerState;
  items: ScheduleRow[];
  /** The agents a schedule can be given to from here: the others are set up on the computer. */
  agents: { id: string; name: string }[];
}

export interface SchedulePage {
  detail: ScheduleDetail & { bot_name: string };
  /** Newest first. null: they did not come. */
  runs: RunInfo[] | null;
}

export interface NewSchedule {
  agent: string;
  name: string;
  task: string;
  when: ScheduleWhen;
  paused: boolean;
}

export interface SchedulesClient {
  list(signal?: AbortSignal): Promise<SchedulesData>;
  page(agent: string, id: string, signal?: AbortSignal): Promise<SchedulePage>;
  /** The time zone a new schedule starts with. */
  zone(signal?: AbortSignal): Promise<string>;
  /** The next five runs of a trigger and how often it runs in a day. */
  preview(when: ScheduleWhen, signal?: AbortSignal): Promise<SchedulePreviewInfo>;

  add(schedule: NewSchedule, tap: string): Promise<ScheduleInfo>;
  turn(agent: string, id: string, on: boolean, tap: string): Promise<ScheduleInfo>;
  resumeAll(tap: string): Promise<void>;
  /** Resolves when the run has ended; ends it when `signal` is aborted. */
  runNow(agent: string, id: string, signal: AbortSignal, tap: string): Promise<void>;
}

const PREVIEW_RUNS = 5;

export function createSchedulesClient(transport: Transport | null): SchedulesClient {
  if (transport === null) {
    return { list: unpaired, page: unpaired, zone: unpaired, preview: unpaired, add: unpaired, turn: unpaired, resumeAll: unpaired, runNow: unpaired };
  }
  const bots = async (signal?: AbortSignal): Promise<BotInfo[]> => (await read<BotsList>(transport, argv.botsList(), signal)).items ?? [];
  return {
    async list(signal) {
      // The names of the agents: a failure here costs the names and New schedule, not the list.
      const [schedules, agents] = await Promise.all([read<SchedulesList>(transport, argv.schedulesList(), signal), bots(signal).catch(() => [])]);
      const names = new Map(agents.map((bot) => [bot.id, bot.name]));
      return {
        scheduler: schedules.scheduler,
        items: (schedules.items ?? []).map((item) => ({ ...item, bot_name: names.get(item.bot_id) ?? item.bot_id })),
        agents: agents.filter((bot) => bot.kind !== "father" && !bot.is_head).map(({ id, name }) => ({ id, name })),
      };
    },
    async page(agent, id, signal) {
      const [detail, runs, name] = await Promise.all([
        read<ScheduleDetail>(transport, argv.scheduleShow(agent, id), signal),
        read<SchedulesRuns>(transport, argv.scheduleRuns(agent, id), signal).then(
          (data) => data.items ?? [],
          () => null,
        ),
        read<BotInfo>(transport, argv.botsShow(agent), signal).then(
          (bot) => bot.name,
          () => agent,
        ),
      ]);
      return { detail: { ...detail, bot_name: name }, runs };
    },
    zone: async (signal) => (await read<SchedulerStatus>(transport, argv.schedulerStatus(), signal)).default_timezone,
    preview: (when, signal) => read<SchedulePreviewInfo>(transport, argv.schedulesPreview(when, PREVIEW_RUNS), signal),

    add: ({ agent, name, task, when, paused }, tap) => change<ScheduleInfo>(transport, argv.schedulesAdd(agent, name, when, paused), tap, task),
    async turn(agent, id, on, tap) {
      const state = await change<ScheduleState>(transport, on ? argv.scheduleResume(agent, id) : argv.schedulePause(agent, id), tap);
      return state.schedule ?? read<ScheduleDetail>(transport, argv.scheduleShow(agent, id), undefined);
    },
    resumeAll: async (tap) => void (await change(transport, argv.schedulesResumeAll(), tap)),
    runNow: (agent, id, signal, tap) => runScheduleNow(transport, agent, id, signal, tap),
  };
}
